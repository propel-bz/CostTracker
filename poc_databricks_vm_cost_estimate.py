#!/usr/bin/env python3
"""
Databricks Job-Cluster VM-Infrastructure Cost Estimate -- Proof of Concept
=============================================================================

Estimates the Azure VM-infrastructure cost of Databricks JOB CLUSTERS (the
ephemeral clusters `MULTI_TASK` job runs spin up and tear down per-task) for
a given calendar month, using Databricks' own Jobs/Clusters REST APIs to
find real node-hours, and the live Azure Retail Prices API
(https://prices.azure.com/api/retail/prices, no auth) to price them.

STATUS: proof of concept, not production code.

WHAT THIS SCRIPT DOES NOT AND CANNOT COMPUTE -- READ THIS FIRST
-------------------------------------------------------------------------
This script prices the underlying Azure VMs job clusters run ON. It does
NOT, and structurally CANNOT from this environment, compute the Databricks
DBU (software-license) premium layered on top of that VM cost -- that
requires reading Databricks' own `system.billing.usage` system table via a
SQL warehouse, and this workspace currently has (a) no Unity Catalog grant
on the `system.billing` schema, and (b) no SQL warehouse provisioned at all
to run that query even if the grant existed. This is a genuine, disclosed
environment limitation, NOT a bug in this script to chase further.

EVERY dollar figure this script prints is therefore a VM-INFRASTRUCTURE
FLOOR ONLY -- never the real Databricks bill. For real production
workloads the DBU premium is typically the LARGER of the two components.
This is stated again, loudly, next to every total this script produces
(see `DBU_UNAVAILABLE_NOTE` below) so it is never mistaken for a complete
cost figure.

METHODOLOGY -- PROVEN LIVE (2026-06 period, workspace `propel-databricks`,
host `adb-216207406194761.1.azuredatabricks.net`, workspace ID
216207406194761, managed resource group `databricks-app`) -- implemented
faithfully below, not re-derived from scratch:

  1. FETCHING RUNS FOR THE PERIOD
     `GET /api/2.1/jobs/runs/list` supports `start_time_from`/`start_time_to`
     (epoch milliseconds) and `expand_tasks=true`; max `limit=25` per page,
     paginated via `next_page_token`.

     CONFIRMED BUG in Databricks' own API: once a `next_page_token` is used,
     subsequent pages silently DROP the `start_time_from`/`start_time_to`
     filter and can return runs outside the requested window. This script
     never trusts pagination to respect the time filter -- every run
     returned, on every page, is POST-FILTERED against the real
     `[period_start_ms, period_end_ms)` boundary this script computed itself
     (see `_filter_runs_to_window`), and the count of runs discarded that
     way is surfaced explicitly in the report (never silently dropped).

     SECOND, SEPARATE, CONFIRMED BUG in the same endpoint: `expand_tasks=true`
     only actually returns a populated `tasks` array on page 1 (the initial
     request, no `page_token`) -- every subsequent page fetched via
     `page_token` returns each of its runs with the `tasks` key either
     absent or an empty list, even though `expand_tasks=true` is still being
     passed on every request. Live-confirmed 2026-07-20 against period
     2026-06 (workspace `propel-databricks`): page 1 returned 25/25 runs
     with a populated `tasks` key; every one of pages 2+ returned 0/n runs
     with `tasks` present. Left unhandled this silently zeroes out task/
     timing data (and therefore node-hours) for every run discovered past
     page 1 -- 49 of 74 in-window runs (66%) in that live period -- without
     erroring or logging anything, since an empty/missing `tasks` list looks
     identical to "a run that genuinely has zero tasks". THE FIX: after
     windowing, every run (checked UNIVERSALLY across ALL pages, not
     special-cased to "page 2+", in case this doesn't hold strictly
     page-1-only for every workspace/condition) whose `tasks` key is
     missing or empty is individually backfilled via
     `GET /api/2.1/jobs/runs/get?run_id=...`, which reliably returns a full
     `tasks` array regardless of which list page the run was found on (see
     `DatabricksClient.get_run` / `_backfill_missing_task_runs`). This costs
     up to one extra API call per affected run -- expected and intentional,
     not something this script tries to avoid via batching or a shortcut.
     The backfilled-run count (and any runs where the backfill itself
     failed) is surfaced explicitly in the report, same discipline as the
     pagination-window discard count above -- never silently absorbed.

  2. PER-TASK TIMING (Tier 2 duration source -- see section 3 for Tier 1)
     Runs here are `MULTI_TASK` format with run-level `run_duration` /
     `execution_duration` == 0 -- real timing lives per-task. This script
     uses `task.end_time - task.start_time` (NOT `task.execution_duration`
     alone -- confirmed live that `execution_duration` excludes real,
     billed cluster-startup/setup time, undercounting a sampled task's real
     node time by ~71%). Tasks sharing one ephemeral job cluster (grouped by
     `cluster_instance.cluster_id`) have their timestamps combined:
     `min(start)` to `max(end)` across all of them is that cluster's active
     window. This task-timestamp-derived window is used ONLY for Tier 2
     (`approximate`) clusters -- see section 3 for why Tier 1 clusters use a
     different, more accurate duration source instead.

     Tasks in state `SKIPPED` or with `result_state == UPSTREAM_FAILED`
     (from a failed/canceled upstream run) never reached a cluster --
     correctly zero compute for those, NOT a data gap. They are excluded
     from node-hour totals but their count is still reported, never hidden.

  3. RESOLVING CLUSTER SPEC -- two-tier confidence, neither guessed:
       Tier 1 (`computed`): `GET /api/2.1/clusters/get?cluster_id=...`.
       Databricks retains terminated ephemeral-cluster metadata for roughly
       30 days from "now" at query time. When this succeeds, the real
       `node_type_id` / `driver_node_type_id` / `num_workers` (or
       `autoscale`) / single-node flag (`custom_tags.ResourceClass` ==
       "SingleNode", or `spark_conf["spark.databricks.cluster.profile"]` ==
       "singleNode", or `num_workers == 0`) and
       `azure_attributes.availability` come straight from this response --
       and so does this cluster's DURATION: this same response's OWN real
       `start_time` / `terminated_time` fields (both epoch ms, confirmed
       live 2026-07-20 against 5 real terminated job clusters in this
       workspace), NOT the task-timestamp window from section 2. A real
       cluster's billed uptime starts at real provisioning/boot (pulling the
       cluster image, initializing Spark) BEFORE its first task's own
       start_time -- real, billed Azure VM time no task timestamp captures --
       so task-timestamp duration would undercount a Tier-1-resolved
       cluster's real node-hours. `duration_source` on each cluster's report
       line is `cluster_lifecycle` when this succeeds. On the rare cluster
       where Tier 1 spec resolution succeeds but this SAME response's
       `start_time`/`terminated_time` pair is missing or invalid (a data-
       quality edge case, not expected for a real terminated ephemeral job
       cluster but handled explicitly rather than assumed away), this script
       falls back to the section-2 task-timestamp window for THAT CLUSTER
       ONLY, labeled `tier1_missing_lifecycle_fallback` -- distinct from a
       general Tier 2/approximate case, since spec confidence is still Tier
       1/computed even though duration fell back.

       Tier 2 (`approximate`, only when Tier 1 fails -- retention expired,
       permission error, or any other failure): falls back, IN ORDER, to:
         (a) another cluster from the SAME job_id whose Tier-1 lookup DID
             succeed in this same run's data (its resolved spec is reused),
         (b) the job's OWN current stored cluster spec via
             `GET /api/2.1/jobs/get?job_id=...` (its `new_cluster` template,
             either inline on a task or referenced via `job_cluster_key` /
             `job_clusters[]`) if the job definition itself still exists,
         (c) as a last resort, extrapolation from the DOMINANT spec observed
             across every other Tier-1-resolved cluster in this run's own
             data (in the live run this proved out at 100%: every
             resolvable cluster in this workspace was single-node
             `Standard_F8`, Spot-with-fallback).
       Every one of these three sub-paths is labeled `approximate` in its
       note, distinct from Tier 1's `computed` -- this script never blends
       the two confidence levels into one unlabeled number. ALL THREE Tier 2
       sub-paths use the section-2 task-timestamp window as their duration
       (there is no cluster-lifecycle response to read a real start_time/
       terminated_time from once Tier 1 itself has failed) -- this was, and
       remains, the correct fallback per the original design; only Tier 1's
       duration source changed. The per-cluster
       breakdown always shows which tier produced which cluster's figure,
       and the report's totals are split into a computed-node-hours portion
       and an approximate-node-hours portion so the blend is visible, not
       hidden inside one blended total.

       A single-node cluster (`num_workers == 0`, driver serves as worker)
       counts as 1 node's worth of node-hours for its active window, never
       2 (driver + worker). A multi-worker cluster counts driver-hours +
       (num_workers x worker-hours) as SEPARATE node-type buckets if the
       driver and worker node types differ, or as one combined bucket if
       they're the same type.

  4. PRICING -- live, and a RANGE, not a false-precision point estimate.
     For each distinct `node_type_id` actually observed, this script queries
     the live Azure Retail Prices API for BOTH the Linux on-demand
     (`type eq 'Consumption'`, `meterName` without "Spot"/"Low Priority")
     rate AND the Spot rate (`meterName` containing "Spot") for the same
     SKU/region -- since the real clusters here are confirmed
     `azure_attributes.availability: SPOT_WITH_FALLBACK_AZURE`. BOTH totals
     are reported: an on-demand-priced total and a Spot-priced total, framed
     as "actual cost likely falls in this range" -- this script cannot know,
     from data available to it, how much of the real runtime was actually
     served by Spot capacity vs. fell back to on-demand, so it never
     collapses the two into one fabricated blended number.

     Same single-match-only discipline used elsewhere in this project: if
     more than one Retail Prices row matches a SKU/region/type/Spot-vs-not
     combination, this script refuses to guess and reports `unavailable`
     for that specific lookup rather than picking one arbitrarily.

  5. SECURITY -- job_parameters / named_parameters / spark_env_vars / any
     other task or cluster config field may contain embedded secrets
     (CONFIRMED present in this real workspace -- e.g. client API keys
     hardcoded in some job parameter defaults; these belong to Propel's
     clients, not this task). This script NEVER reads, logs, prints,
     persists, or otherwise surfaces those fields anywhere -- every
     extraction function below reads a small, explicit WHITELIST of
     specific fields only (task_key, start_time, end_time, cluster_id,
     life_cycle_state, result_state, node_type_id, driver_node_type_id,
     num_workers, autoscale, a single custom_tags key, a single spark_conf
     key, azure_attributes.availability) -- it never serializes or dumps a
     whole raw run/task/cluster/job object. `_redact_for_debug()` below is
     available for ad hoc development debugging (recursively strips any
     dict key that looks like one of the risky ones) but is NOT called from
     any normal code path in this script.

CREDENTIALS / LIVE MODE
------------------------
Reads a `.env` file in the working directory if present (no python-dotenv
dependency -- see load_dotenv() below, copied verbatim from
poc_org_cost_allocation.py / poc_azure_cost_usage.py so all of this
project's PoCs behave identically). Real environment variables always win
over the file. Copy .env.example to .env and fill in what you have.

  DATABRICKS_HOST             REQUIRED for any live run. The workspace
                              instance hostname, e.g.
                              adb-216207406194761.1.azuredatabricks.net --
                              this script deliberately does NOT guess it.

  DATABRICKS_TOKEN            A static Databricks token (personal access
                              token, or a pre-issued OAuth token) used
                              DIRECTLY as the bearer token -- no exchange.
                              If set, this takes precedence over the
                              client-credentials pair below and the OAuth
                              exchange is skipped entirely.

  DATABRICKS_CLIENT_ID        A service principal's OAuth client-credentials
  DATABRICKS_CLIENT_SECRET    pair, used ONLY if DATABRICKS_TOKEN is unset.
                              Exchanged for a short-lived bearer token via
                              `POST https://{DATABRICKS_HOST}/oidc/v1/token`
                              (HTTP Basic auth: client_id/client_secret,
                              `grant_type=client_credentials`,
                              `scope=all-apis`) -- confirmed live token TTL
                              exactly 3600s (via the returned token's JWT
                              `exp`-`iat`, with `expires_in` from the token
                              response preferred when present). Refreshed
                              automatically ~60s before expiry.

  Auth is a COMPLETELY SEPARATE auth domain from Azure AD/ARM -- Databricks
  has its own token, not an Azure AD one, even though the workspace itself
  runs on Azure.

  (live mode needs `pip install requests`, already a project dependency;
  --mock mode needs nothing beyond the standard library and makes ZERO
  network calls -- see MockDatabricksClient/_mock_retail_lookup below.)

Usage:
  python poc_databricks_vm_cost_estimate.py --mock

  python poc_databricks_vm_cost_estimate.py --period 2026-06

  python poc_databricks_vm_cost_estimate.py --mock --json
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Optional


# --------------------------------------------------------------------------
# .env loading -- minimal, dependency-free. Real env vars always win.
# Copied verbatim from poc_org_cost_allocation.py / poc_azure_cost_usage.py
# so every PoC in this project behaves identically; do not let this drift.
# --------------------------------------------------------------------------

def load_dotenv(path: str = ".env") -> None:
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip().strip('"').strip("'")
            if key:
                os.environ.setdefault(key, value)


# --------------------------------------------------------------------------
# Period math
# --------------------------------------------------------------------------

PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

DEFAULT_REGION = "centralindia"  # this workspace's confirmed ARM region


def default_period() -> str:
    """Last calendar month relative to today, as YYYY-MM."""
    today = date.today()
    first_of_this_month = today.replace(day=1)
    last_month_end = first_of_this_month - timedelta(days=1)
    return last_month_end.strftime("%Y-%m")


def month_bounds(period: str) -> tuple[datetime, datetime]:
    """(start, end_exclusive) as timezone-aware UTC datetimes for `period`
    (YYYY-MM) -- end_exclusive is the first instant of the FOLLOWING month."""
    if not PERIOD_RE.match(period):
        raise ValueError(f"--period must look like YYYY-MM, got: {period!r}")
    year, month = (int(p) for p in period.split("-"))
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    end = datetime(year + 1, 1, 1, tzinfo=timezone.utc) if month == 12 else datetime(year, month + 1, 1, tzinfo=timezone.utc)
    return start, end


def _epoch_ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def _normalize_host(host: str) -> str:
    return host.strip().replace("https://", "").replace("http://", "").rstrip("/")


# --------------------------------------------------------------------------
# Security -- see module docstring section 5. Not used on any normal code
# path; kept available for ad hoc development debugging only.
# --------------------------------------------------------------------------

SENSITIVE_KEYS = frozenset({
    "job_parameters", "named_parameters", "spark_env_vars", "parameters",
    "notebook_params", "python_params", "base_parameters", "widget_parameters",
    "sql_params", "pipeline_params", "environment_key",
})


def _redact_for_debug(obj):
    """Recursively strips any dict key in SENSITIVE_KEYS (case-insensitive)
    before an object is allowed to reach stdout/stderr/a file. This script's
    normal code paths never call this -- they only ever extract a small
    whitelist of specific fields (see extract_task_timings /
    _parse_cluster_spec_fields) and never print a raw run/task/cluster/job
    object at all. This exists purely so a developer debugging this script
    later has a safe way to dump a raw object if they ever need to."""
    if isinstance(obj, dict):
        return {k: ("<redacted>" if k.lower() in SENSITIVE_KEYS else _redact_for_debug(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_redact_for_debug(v) for v in obj]
    return obj


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------

class DatabricksUsageError(Exception):
    """Base class for this script's own errors."""


class DatabricksAuthError(DatabricksUsageError):
    """Failed to obtain/refresh a Databricks bearer token."""


# --------------------------------------------------------------------------
# Auth -- OAuth client-credentials exchange, or a static token passthrough.
# "Pure live": only constructed with genuinely present credentials.
# --------------------------------------------------------------------------

def _jwt_claims(token: str) -> dict:
    """Decodes (without verifying signature -- this script only ever reads
    its OWN freshly-issued token's claims to learn its expiry, it never
    trusts a third-party token) the middle segment of a JWT. Returns {} for
    anything that doesn't parse as a 3-part JWT -- callers must treat that
    as 'expiry unknown', not an error."""
    parts = token.split(".")
    if len(parts) != 3:
        return {}
    payload = parts[1]
    padding = "=" * (-len(payload) % 4)
    try:
        decoded = base64.urlsafe_b64decode(payload + padding)
        return json.loads(decoded)
    except Exception:
        return {}


class DatabricksAuth:
    """Resolves a bearer token for `host`. If `static_token` is given, it's
    returned as-is forever (no expiry tracking -- this script has no way to
    know a static PAT's lifetime, and PATs are typically long-lived by
    design). Otherwise exchanges client_id/client_secret for a short-lived
    OAuth token via POST {host}/oidc/v1/token, caching it and refreshing
    automatically ~60s before expiry (confirmed live TTL exactly 3600s)."""

    REFRESH_BUFFER_SECONDS = 60

    def __init__(self, host: str, client_id: Optional[str] = None, client_secret: Optional[str] = None, static_token: Optional[str] = None):
        self.host = _normalize_host(host)
        self._client_id = client_id
        self._client_secret = client_secret
        self._static_token = static_token
        self._cached_token: Optional[str] = None
        self._expires_at: float = 0.0

    def get_token(self) -> str:
        if self._static_token:
            return self._static_token
        now = time.time()
        if self._cached_token and now < (self._expires_at - self.REFRESH_BUFFER_SECONDS):
            return self._cached_token
        if not (self._client_id and self._client_secret):
            raise DatabricksAuthError(
                "No DATABRICKS_TOKEN and no DATABRICKS_CLIENT_ID/DATABRICKS_CLIENT_SECRET pair available "
                "to obtain a bearer token."
            )
        import requests

        try:
            resp = requests.post(
                f"https://{self.host}/oidc/v1/token",
                auth=(self._client_id, self._client_secret),
                data={"grant_type": "client_credentials", "scope": "all-apis"},
                timeout=30,
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            raise DatabricksAuthError(
                f"OAuth client-credentials exchange against https://{self.host}/oidc/v1/token failed: "
                f"{type(e).__name__}: {e}"
            ) from e

        token = data.get("access_token")
        if not token:
            raise DatabricksAuthError("OAuth token response had no access_token field.")

        expires_in = data.get("expires_in")
        if expires_in:
            expires_at = now + float(expires_in)
        else:
            claims = _jwt_claims(token)
            exp = claims.get("exp")
            expires_at = float(exp) if exp else (now + 3600.0)  # confirmed live TTL fallback assumption

        self._cached_token = token
        self._expires_at = expires_at
        return token


# --------------------------------------------------------------------------
# Databricks REST client -- "pure live": every method assumes a genuinely
# present host + token provider.
# --------------------------------------------------------------------------

RUNS_LIST_PATH = "/api/2.1/jobs/runs/list"
RUNS_GET_PATH = "/api/2.1/jobs/runs/get"
CLUSTER_GET_PATH = "/api/2.1/clusters/get"
JOB_GET_PATH = "/api/2.1/jobs/get"
RUNS_LIST_PAGE_LIMIT = 25


def _filter_runs_to_window(raw_runs: list[dict], start_ms: int, end_ms: int) -> tuple[list[dict], int]:
    """Post-filters every run returned by /jobs/runs/list against the real
    [start_ms, end_ms) boundary this script computed itself -- REQUIRED
    because next_page_token-based subsequent pages silently drop the
    start_time_from/start_time_to filter (confirmed live bug), so
    pagination cannot be trusted to respect the requested window on its
    own. Returns (runs_actually_in_window, discarded_count)."""
    in_window = [r for r in raw_runs if start_ms <= (r.get("start_time") or -1) < end_ms]
    return in_window, len(raw_runs) - len(in_window)


def _backfill_missing_task_runs(client, runs: list[dict]) -> tuple[int, int]:
    """THE FIX for the second pagination bug documented in the module docstring: `expand_tasks=true`
    only actually returns a populated `tasks` array on page 1 of /jobs/runs/list -- confirmed live
    that every subsequent page_token-fetched page returns each run with `tasks` missing/empty
    regardless. This check is applied UNIVERSALLY to every run passed in (not special-cased to
    "came from page 2+") in case that isn't strictly true for every workspace/condition. For any
    run whose `tasks` key is falsy (absent, None, or an empty list), issues an individual
    `GET /api/2.1/jobs/runs/get?run_id=...` (via `client.get_run`) and, on success, replaces that
    run's `tasks` IN PLACE with the real array from that response -- runs/get reliably returns a
    full `tasks` array regardless of which list page the run was originally found on.

    Mutates the dicts in `runs` in place (same objects also referenced by the pre-filter raw_runs
    list in `DatabricksClient.list_job_runs` -- fine, since backfilling is the whole point).

    Returns (backfilled_count, backfill_failed_count) -- a run counts as "failed" if it had no
    usable run_id to look up, or if runs/get itself failed, or if runs/get succeeded but STILL came
    back with no usable tasks (all three are surfaced identically to the report; this script never
    silently drops a run whose tasks it could not recover -- it proceeds with an empty tasks list
    for that run, same as it would have without the fix, and the failure is counted so it's visible,
    not hidden)."""
    backfilled = 0
    failed = 0
    for run in runs:
        if run.get("tasks"):
            continue
        run_id = run.get("run_id")
        if run_id is None:
            failed += 1
            continue
        run_data, err = client.get_run(run_id)
        if run_data is not None and run_data.get("tasks"):
            run["tasks"] = run_data["tasks"]
            backfilled += 1
        else:
            failed += 1
    return backfilled, failed


class DatabricksClient:
    def __init__(self, host: str, token_provider: Callable[[], str]):
        self.host = _normalize_host(host)
        self._token_provider = token_provider

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._token_provider()}"}

    def list_job_runs(self, start_ms: int, end_ms: int) -> tuple[list[dict], int, int, int, int]:
        """Fully paginates /api/2.1/jobs/runs/list (expand_tasks=true,
        limit=25 -- the documented per-page max) via next_page_token, then
        post-filters every returned run against [start_ms, end_ms) (see
        _filter_runs_to_window), THEN backfills any in-window run whose
        `tasks` came back missing/empty via an individual
        GET /api/2.1/jobs/runs/get call (see _backfill_missing_task_runs --
        confirmed live that expand_tasks=true only actually populates `tasks`
        on page 1; every later page_token-fetched page drops it regardless).
        Returns (runs_in_window, raw_fetched_count, discarded_count,
        tasks_backfilled_count, tasks_backfill_failed_count)."""
        import requests

        raw_runs: list[dict] = []
        next_token: Optional[str] = None
        while True:
            if next_token:
                # Per Databricks' own documented pagination contract, page_token supersedes the other
                # filter parameters on subsequent requests -- and, confirmed live, start_time_from/
                # start_time_to are silently dropped/ignored once page_token is in play regardless.
                # Hence this script never relies on the server to keep honoring the window past page 1;
                # every run from every page is post-filtered locally (see _filter_runs_to_window).
                params = {"page_token": next_token}
            else:
                params = {
                    "expand_tasks": "true",
                    "limit": RUNS_LIST_PAGE_LIMIT,
                    "start_time_from": start_ms,
                    "start_time_to": end_ms,
                }
            resp = requests.get(f"https://{self.host}{RUNS_LIST_PATH}", headers=self._headers(), params=params, timeout=60)
            resp.raise_for_status()
            data = resp.json()
            raw_runs.extend(data.get("runs", []) or [])
            next_token = data.get("next_page_token")
            if not data.get("has_more") or not next_token:
                break

        in_window, discarded = _filter_runs_to_window(raw_runs, start_ms, end_ms)
        # THE FIX (second, separate pagination bug -- see module docstring): expand_tasks=true only
        # actually populates `tasks` on page 1; backfill any in-window run missing it via runs/get.
        # Done AFTER windowing (not before) so this never wastes a call on a run that's getting
        # discarded anyway -- but the missing-tasks check itself is universal across every run here,
        # regardless of which page it came from.
        backfilled, backfill_failed = _backfill_missing_task_runs(self, in_window)
        return in_window, len(raw_runs), discarded, backfilled, backfill_failed

    def get_run(self, run_id) -> tuple[Optional[dict], Optional[str]]:
        """Backfill path for the expand_tasks page-1-only bug (see module docstring and
        _backfill_missing_task_runs): GET /api/2.1/jobs/runs/get?run_id=... -- confirmed live this
        reliably returns a full `tasks` array for a run regardless of which /jobs/runs/list page
        that run was originally discovered on. Returns (data, None) on success, or (None, reason) on
        any failure -- same failure-handling shape as get_cluster/get_job."""
        import requests

        try:
            resp = requests.get(f"https://{self.host}{RUNS_GET_PATH}", headers=self._headers(), params={"run_id": run_id}, timeout=30)
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"
        if resp.status_code == 200:
            return resp.json(), None
        try:
            body = resp.json()
            reason = f"HTTP {resp.status_code} {body.get('error_code', '')}: {body.get('message', '')}"
        except Exception:
            reason = f"HTTP {resp.status_code}: {resp.text[:200]}"
        return None, reason[:300]

    def get_cluster(self, cluster_id: str) -> tuple[Optional[dict], Optional[str]]:
        """Tier 1: GET /api/2.1/clusters/get. Returns (data, None) on
        success, or (None, reason) on any failure (retention expired,
        permission error, network error, ...) -- callers treat ANY failure
        the same way (fall through to Tier 2), the reason is purely for the
        report's note text."""
        import requests

        try:
            resp = requests.get(f"https://{self.host}{CLUSTER_GET_PATH}", headers=self._headers(), params={"cluster_id": cluster_id}, timeout=30)
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"
        if resp.status_code == 200:
            return resp.json(), None
        try:
            body = resp.json()
            reason = f"HTTP {resp.status_code} {body.get('error_code', '')}: {body.get('message', '')}"
        except Exception:
            reason = f"HTTP {resp.status_code}: {resp.text[:200]}"
        return None, reason[:300]

    def get_job(self, job_id) -> tuple[Optional[dict], Optional[str]]:
        """Tier 2b: GET /api/2.1/jobs/get -- the job's CURRENT stored
        definition (may have changed since the run this cluster belongs to
        actually executed, hence 'approximate' not 'computed')."""
        import requests

        try:
            resp = requests.get(f"https://{self.host}{JOB_GET_PATH}", headers=self._headers(), params={"job_id": job_id}, timeout=30)
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"
        if resp.status_code == 200:
            return resp.json(), None
        try:
            body = resp.json()
            reason = f"HTTP {resp.status_code} {body.get('error_code', '')}: {body.get('message', '')}"
        except Exception:
            reason = f"HTTP {resp.status_code}: {resp.text[:200]}"
        return None, reason[:300]


# --------------------------------------------------------------------------
# Task/run extraction -- WHITELIST ONLY. See module docstring section 5:
# job_parameters/named_parameters/spark_env_vars/any other task config may
# contain embedded client secrets in this real workspace -- these functions
# never read those fields, never serialize a whole task/run dict.
# --------------------------------------------------------------------------

@dataclass
class TaskTiming:
    task_key: str
    run_id: Optional[int]
    job_id: Optional[int]
    cluster_id: str
    start_time_ms: int
    end_time_ms: int


def _task_state(task: dict) -> tuple[str, str]:
    state = task.get("state") or {}
    return state.get("life_cycle_state", "") or "", state.get("result_state", "") or ""


def _is_skipped_or_upstream_failed(task: dict) -> bool:
    life_cycle, result = _task_state(task)
    return life_cycle == "SKIPPED" or result == "UPSTREAM_FAILED" or life_cycle == "UPSTREAM_FAILED"


def extract_task_timings(runs: list[dict]) -> tuple[list[TaskTiming], int, int, int]:
    """Walks expand_tasks=true run objects. Returns:
      (timings_with_usable_cluster_window, tasks_total, skipped_or_upstream_failed_count,
       excluded_no_cluster_or_timing_count)

    Only ever reads task_key/run_id/job_id/cluster_instance.cluster_id/
    start_time/end_time/state.life_cycle_state/state.result_state -- see
    module docstring section 5."""
    timings: list[TaskTiming] = []
    tasks_total = 0
    skipped_count = 0
    excluded_count = 0
    for run in runs:
        run_id = run.get("run_id")
        job_id = run.get("job_id")
        for task in (run.get("tasks") or []):
            tasks_total += 1
            if _is_skipped_or_upstream_failed(task):
                skipped_count += 1
                continue
            cluster_id = ((task.get("cluster_instance") or {}).get("cluster_id"))
            start_ms = task.get("start_time") or 0
            end_ms = task.get("end_time") or 0
            if not cluster_id or not start_ms or not end_ms or end_ms <= start_ms:
                excluded_count += 1
                continue
            timings.append(TaskTiming(
                task_key=str(task.get("task_key", "")),
                run_id=run_id, job_id=job_id, cluster_id=cluster_id,
                start_time_ms=start_ms, end_time_ms=end_ms,
            ))
    return timings, tasks_total, skipped_count, excluded_count


def group_cluster_windows(timings: list[TaskTiming]) -> dict[str, dict]:
    """cluster_id -> {"start_ms": min(task starts), "end_ms": max(task ends),
    "job_ids": {job ids of tasks sharing this cluster}, "task_count": n}."""
    by_cluster: dict[str, dict] = {}
    for t in timings:
        e = by_cluster.setdefault(t.cluster_id, {"start_ms": t.start_time_ms, "end_ms": t.end_time_ms, "job_ids": set(), "task_count": 0})
        e["start_ms"] = min(e["start_ms"], t.start_time_ms)
        e["end_ms"] = max(e["end_ms"], t.end_time_ms)
        if t.job_id is not None:
            e["job_ids"].add(t.job_id)
        e["task_count"] += 1
    return by_cluster


# --------------------------------------------------------------------------
# Cluster spec resolution -- two-tier, see module docstring section 3.
# --------------------------------------------------------------------------

@dataclass
class ClusterSpec:
    cluster_id: str
    node_type_id: Optional[str]
    driver_node_type_id: Optional[str]
    num_workers: float  # 0 for single-node; may be a non-integer autoscale midpoint
    is_single_node: bool
    availability: Optional[str]
    resolution: str  # "computed" (Tier 1) | "approximate" (Tier 2) | "unavailable"
    note: str
    # Tier 1 ONLY: this cluster's own real lifecycle timestamps (epoch ms) from the SAME
    # clusters/get response `_parse_cluster_spec_fields` read node-spec fields from -- see
    # `_parse_cluster_lifecycle`. None for Tier 2/unavailable (those always use task-timestamp-
    # derived duration), and also None for a Tier 1 cluster whose clusters/get response is missing
    # a usable start_time/terminated_time pair (data-quality edge case -- see resolve_all_cluster_specs).
    real_start_ms: Optional[int] = None
    real_terminated_ms: Optional[int] = None


def _parse_cluster_spec_fields(data: dict) -> dict:
    """Pulls ONLY the specific whitelisted fields this script needs from a
    clusters/get-shaped dict (a real GET response, or a job's stored
    new_cluster template -- both shaped the same way for these fields).
    Deliberately never reads spark_env_vars or the full custom_tags/
    spark_conf dicts -- only ever a single named key out of each."""
    autoscale = data.get("autoscale")
    num_workers = data.get("num_workers")
    used_midpoint = False
    if num_workers is None and autoscale:
        lo, hi = autoscale.get("min_workers"), autoscale.get("max_workers")
        if lo is not None and hi is not None:
            num_workers = (lo + hi) / 2.0
            used_midpoint = True
    custom_tags = data.get("custom_tags") or {}
    spark_conf = data.get("spark_conf") or {}
    is_single_node = (
        custom_tags.get("ResourceClass") == "SingleNode"
        or spark_conf.get("spark.databricks.cluster.profile") == "singleNode"
        or num_workers == 0
    )
    azure_attrs = data.get("azure_attributes") or {}
    return {
        "node_type_id": data.get("node_type_id"),
        "driver_node_type_id": data.get("driver_node_type_id") or data.get("node_type_id"),
        "num_workers": 0.0 if is_single_node else float(num_workers or 0),
        "is_single_node": is_single_node,
        "availability": azure_attrs.get("availability"),
        "used_autoscale_midpoint": used_midpoint,
    }


def _parse_cluster_lifecycle(data: dict) -> tuple[Optional[int], Optional[int]]:
    """Tier 1 ONLY: pulls this cluster's own REAL lifecycle timestamps (epoch ms) out of the
    SAME clusters/get response `_parse_cluster_spec_fields` reads node-spec fields from --
    confirmed LIVE 2026-07-20 (GET /api/2.1/clusters/get against 5 real terminated ephemeral job
    clusters in this workspace) that the field names are exactly `start_time` and
    `terminated_time`, both top-level, both epoch milliseconds.

    This is the cluster's REAL billed Azure VM uptime -- start_time precedes the first task's own
    start_time (confirmed live; provisioning/boot: pulling the cluster image, initializing Spark,
    etc. -- real, billed node time no task timestamp captures), and terminated_time follows the
    last task's end_time (post-task teardown). Task-timestamp-derived duration (`min(task starts)`
    to `max(task ends)`) UNDERCOUNTS a Tier-1-resolved cluster's real node-hours for this reason,
    and must NOT be used for any cluster where this succeeds -- see compute_node_hours.

    Returns (None, None) -- NOT (0, 0) -- if either field is absent, falsy, or the pair is
    non-positive-duration; callers MUST treat that as 'this specific cluster's real duration is
    unavailable despite Tier 1 spec resolution succeeding' (a distinct, narrower case than a
    general Tier 2 fallback) and fall back to task-timestamp-derived duration for THAT CLUSTER
    ONLY, labeled as such -- never silently substitute 0 node-hours."""
    start_ms = data.get("start_time")
    terminated_ms = data.get("terminated_time")
    if not start_ms or not terminated_ms or terminated_ms <= start_ms:
        return None, None
    return start_ms, terminated_ms


def _extract_job_cluster_spec(job_data: dict) -> Optional[dict]:
    """Tier 2b helper: pulls a new_cluster spec dict out of a /jobs/get
    response -- either inline on a task, or referenced by job_cluster_key
    against the top-level job_clusters[] list. Only reads
    settings/tasks/job_clusters/new_cluster/job_cluster_key/task_key --
    never job_parameters or any task's own parameter fields."""
    settings = job_data.get("settings") or {}
    job_clusters_by_key = {
        jc.get("job_cluster_key"): jc.get("new_cluster")
        for jc in (settings.get("job_clusters") or [])
        if jc.get("job_cluster_key") and jc.get("new_cluster")
    }
    for task in (settings.get("tasks") or []):
        if task.get("new_cluster"):
            return task["new_cluster"]
        jck = task.get("job_cluster_key")
        if jck and jck in job_clusters_by_key:
            return job_clusters_by_key[jck]
    return None


def _spec_key(fields: dict) -> tuple:
    return (fields.get("node_type_id"), fields.get("driver_node_type_id"), fields.get("num_workers"), fields.get("is_single_node"), fields.get("availability"))


def _dominant_fields(all_fields: list[dict]) -> Optional[dict]:
    """Most-common (node_type_id, driver_node_type_id, num_workers,
    is_single_node, availability) tuple across a list of resolved field
    dicts -- Tier 2's last-resort extrapolation source."""
    if not all_fields:
        return None
    counts: dict[tuple, int] = {}
    representative: dict[tuple, dict] = {}
    for f in all_fields:
        k = _spec_key(f)
        counts[k] = counts.get(k, 0) + 1
        representative.setdefault(k, f)
    best_key = max(counts, key=lambda k: counts[k])
    best = dict(representative[best_key])
    best["_dominant_count"] = counts[best_key]
    best["_dominant_total"] = len(all_fields)
    return best


def resolve_all_cluster_specs(client, cluster_windows: dict[str, dict]) -> dict[str, ClusterSpec]:
    tier1: dict[str, ClusterSpec] = {}
    tier1_fields: dict[str, dict] = {}
    tier1_errors: dict[str, str] = {}

    for cluster_id in cluster_windows:
        data, err = client.get_cluster(cluster_id)
        if data is not None:
            fields = _parse_cluster_spec_fields(data)
            real_start_ms, real_terminated_ms = _parse_cluster_lifecycle(data)
            note = f"Tier 1 (computed): GET /api/2.1/clusters/get succeeded for cluster {cluster_id}."
            if fields.get("used_autoscale_midpoint"):
                note += (
                    " NOTE: num_workers was not fixed (autoscaling cluster) -- used the midpoint of "
                    "min_workers/max_workers as an APPROXIMATE worker count for node-hour math; the "
                    "cluster spec resolution itself is still Tier 1/computed."
                )
            if real_start_ms is not None:
                note += (
                    " Node-hours use this cluster's OWN real start_time/terminated_time from this same "
                    "response (real billed Azure VM uptime, includes provisioning/boot before the first "
                    "task started) -- NOT task-timestamp-derived duration."
                )
            else:
                note += (
                    " DATA QUALITY NOTE: Tier 1 spec resolved but this cluster's own real "
                    "start_time/terminated_time was missing or invalid in the clusters/get response -- "
                    "fell back to task-timestamp-derived duration for THIS CLUSTER ONLY (spec confidence "
                    "is still Tier 1/computed; this is distinct from a general Tier 2/approximate case)."
                )
            tier1_fields[cluster_id] = fields
            tier1[cluster_id] = ClusterSpec(
                cluster_id=cluster_id, node_type_id=fields["node_type_id"], driver_node_type_id=fields["driver_node_type_id"],
                num_workers=fields["num_workers"], is_single_node=fields["is_single_node"], availability=fields["availability"],
                resolution="computed", note=note,
                real_start_ms=real_start_ms, real_terminated_ms=real_terminated_ms,
            )
        else:
            tier1_errors[cluster_id] = err or "clusters/get failed for an unspecified reason"

    dominant = _dominant_fields(list(tier1_fields.values()))
    resolved: dict[str, ClusterSpec] = dict(tier1)

    for cluster_id, err in tier1_errors.items():
        job_ids = cluster_windows[cluster_id]["job_ids"]

        same_job_fields = [tier1_fields[cid] for cid, s in tier1.items() if cluster_windows[cid]["job_ids"] & job_ids]
        if same_job_fields:
            chosen = _dominant_fields(same_job_fields)
            resolved[cluster_id] = ClusterSpec(
                cluster_id=cluster_id, node_type_id=chosen["node_type_id"], driver_node_type_id=chosen["driver_node_type_id"],
                num_workers=chosen["num_workers"], is_single_node=chosen["is_single_node"], availability=chosen["availability"],
                resolution="approximate",
                note=(
                    f"Tier 1 failed ({err}). Tier 2 (approximate): reused the spec from "
                    f"{len(same_job_fields)} other Tier-1-resolved cluster(s) sharing job_id "
                    f"{sorted(job_ids)} in this run's own data -- NOT independently confirmed for this "
                    f"specific cluster_id."
                ),
            )
            continue

        job_spec_fields = None
        job_err = None
        for jid in job_ids:
            jdata, jerr = client.get_job(jid)
            if jdata is not None:
                spec_dict = _extract_job_cluster_spec(jdata)
                if spec_dict:
                    job_spec_fields = _parse_cluster_spec_fields(spec_dict)
                    break
            else:
                job_err = jerr
        if job_spec_fields:
            resolved[cluster_id] = ClusterSpec(
                cluster_id=cluster_id, node_type_id=job_spec_fields["node_type_id"], driver_node_type_id=job_spec_fields["driver_node_type_id"],
                num_workers=job_spec_fields["num_workers"], is_single_node=job_spec_fields["is_single_node"], availability=job_spec_fields["availability"],
                resolution="approximate",
                note=(
                    f"Tier 1 failed ({err}); no other Tier-1-resolved cluster shares this job_id. Tier 2 "
                    f"(approximate): used the job's OWN CURRENT stored cluster spec (GET "
                    f"/api/2.1/jobs/get) -- reflects the job's definition as it exists NOW, which may "
                    f"have changed since this specific run actually executed."
                ),
            )
            continue

        if dominant is not None:
            resolved[cluster_id] = ClusterSpec(
                cluster_id=cluster_id, node_type_id=dominant["node_type_id"], driver_node_type_id=dominant["driver_node_type_id"],
                num_workers=dominant["num_workers"], is_single_node=dominant["is_single_node"], availability=dominant["availability"],
                resolution="approximate",
                note=(
                    f"Tier 1 failed ({err}); no same-job Tier-1 cluster available; job definition "
                    f"unavailable ({job_err or 'no job_id resolved, or job deleted'}). Tier 2 "
                    f"(approximate): EXTRAPOLATED from the DOMINANT spec observed across "
                    f"{dominant['_dominant_count']}/{dominant['_dominant_total']} Tier-1-resolved "
                    f"cluster(s) elsewhere in this run's own data ({dominant['node_type_id']}, "
                    f"{'single-node' if dominant['is_single_node'] else 'multi-worker'}, "
                    f"{dominant['availability']}) -- NO direct evidence for this specific cluster_id."
                ),
            )
            continue

        resolved[cluster_id] = ClusterSpec(
            cluster_id=cluster_id, node_type_id=None, driver_node_type_id=None, num_workers=0.0, is_single_node=False,
            availability=None, resolution="unavailable",
            note=(
                f"Tier 1 failed ({err}); no same-job Tier-1 cluster available; job definition "
                f"unavailable ({job_err or 'no job_id resolved, or job deleted'}); zero Tier-1-resolved "
                f"clusters exist anywhere in this run's data to extrapolate from. Refusing to guess -- "
                f"this cluster's node-hours are excluded from every total below."
            ),
        )

    return resolved


# --------------------------------------------------------------------------
# Node-hours
# --------------------------------------------------------------------------

@dataclass
class ClusterNodeHours:
    cluster_id: str
    job_ids: list
    task_count: int
    hours: float
    node_hours_by_type: dict[str, float]
    resolution: str
    availability: Optional[str]
    note: str
    # "cluster_lifecycle": Tier 1, real clusters/get start_time/terminated_time used (the fix).
    # "tier1_missing_lifecycle_fallback": Tier 1 spec resolved but this cluster's own real lifecycle
    #   timestamps were missing/invalid -- fell back to task-timestamp duration for THIS CLUSTER ONLY.
    # "task_window": Tier 2 (approximate) or unresolved -- task-timestamp-derived duration, unchanged.
    duration_source: str = "task_window"

    def to_dict(self) -> dict:
        return {
            "cluster_id": self.cluster_id, "job_ids": self.job_ids, "task_count": self.task_count,
            "hours": round(self.hours, 3), "node_hours_by_type": {k: round(v, 3) for k, v in self.node_hours_by_type.items()},
            "resolution": self.resolution, "availability": self.availability, "note": self.note,
            "duration_source": self.duration_source,
        }


def compute_node_hours(cluster_windows: dict[str, dict], resolved_specs: dict[str, ClusterSpec]) -> list[ClusterNodeHours]:
    results: list[ClusterNodeHours] = []
    for cluster_id, window in cluster_windows.items():
        spec = resolved_specs[cluster_id]
        task_window_hours = max(0.0, (window["end_ms"] - window["start_ms"]) / 3_600_000.0)
        if spec.resolution == "computed" and spec.real_start_ms is not None and spec.real_terminated_ms is not None:
            # THE FIX: Tier 1 (computed) clusters use their OWN real clusters/get lifecycle
            # duration -- includes real, billed provisioning/boot time before the first task
            # started, which task timestamps never captured -- NOT the task-timestamp window.
            hours = max(0.0, (spec.real_terminated_ms - spec.real_start_ms) / 3_600_000.0)
            duration_source = "cluster_lifecycle"
        elif spec.resolution == "computed":
            # Tier 1 spec resolved, but THIS cluster's real lifecycle timestamps were missing/
            # invalid in its clusters/get response -- fall back to task-timestamp duration for
            # this cluster only (see _parse_cluster_lifecycle), labeled distinctly from Tier 2.
            hours = task_window_hours
            duration_source = "tier1_missing_lifecycle_fallback"
        else:
            # Tier 2 (approximate) or unresolved -- task-timestamp-derived duration, unchanged.
            hours = task_window_hours
            duration_source = "task_window"
        by_type: dict[str, float] = {}
        if spec.resolution != "unavailable" and spec.node_type_id:
            if spec.is_single_node:
                node_type = spec.driver_node_type_id or spec.node_type_id
                by_type[node_type] = by_type.get(node_type, 0.0) + hours * 1.0
            else:
                driver_type = spec.driver_node_type_id or spec.node_type_id
                worker_type = spec.node_type_id
                workers = spec.num_workers or 0.0
                if driver_type == worker_type:
                    by_type[worker_type] = by_type.get(worker_type, 0.0) + hours * (1.0 + workers)
                else:
                    by_type[driver_type] = by_type.get(driver_type, 0.0) + hours * 1.0
                    by_type[worker_type] = by_type.get(worker_type, 0.0) + hours * workers
        results.append(ClusterNodeHours(
            cluster_id=cluster_id, job_ids=sorted(window["job_ids"]), task_count=window["task_count"],
            hours=hours, node_hours_by_type=by_type, resolution=spec.resolution, availability=spec.availability,
            note=spec.note, duration_source=duration_source,
        ))
    return results


# --------------------------------------------------------------------------
# Retail Prices API -- public, unauthenticated. In-process cache, same
# single-match-only discipline as the rest of this project's PoCs.
# --------------------------------------------------------------------------

class RetailPriceCache:
    BASE_URL = "https://prices.azure.com/api/retail/prices"

    def __init__(self, mock: bool = False):
        self._cache: dict[str, list[dict]] = {}
        self._mock = mock

    def query(self, odata_filter: str) -> list[dict]:
        if odata_filter in self._cache:
            return self._cache[odata_filter]
        if self._mock:
            items = _mock_retail_lookup(odata_filter)
        else:
            import requests

            items = []
            url, params = self.BASE_URL, {"$filter": odata_filter}
            while url:
                resp = requests.get(url, params=params, timeout=30)
                resp.raise_for_status()
                data = resp.json()
                items.extend(data.get("Items", []))
                url = data.get("NextPageLink")
                params = None
        self._cache[odata_filter] = items
        return items


def _vm_rate(node_type_id: str, region: str, retail: RetailPriceCache, want_spot: bool) -> tuple[Optional[float], str]:
    kind = "Spot" if want_spot else "on-demand"
    odata = f"armRegionName eq '{region}' and armSkuName eq '{node_type_id}' and type eq 'Consumption'"
    items = retail.query(odata)

    def is_candidate(i: dict) -> bool:
        product = i.get("productName", "")
        if not product.startswith("Virtual Machines"):
            return False  # excludes Cloud Services/HDInsight rows that share the same armSkuName/skuName
        if "windows" in product.lower():
            return False  # Databricks Azure compute nodes run Linux VM images regardless of workspace OS
        meter = i.get("meterName", "").lower()
        # "Low Priority" is a DIFFERENT, legacy Azure discounted-capacity meter, distinct from "Spot" --
        # confirmed live 2026-07-20 this SKU/region has BOTH an "F8/F8s Spot" row and an "F8/F8s Low
        # Priority" row; conflating the two (an earlier version of this check treated both as "the spot
        # rate") produced a false 2-way ambiguous match and a bogus `unavailable` result for a lookup that
        # actually has exactly one unambiguous Spot row. Low Priority is excluded from BOTH the on-demand
        # AND the Spot candidate sets -- it is neither.
        is_spot_meter = "spot" in meter
        is_low_priority_meter = "low priority" in meter
        if is_low_priority_meter:
            return False
        return is_spot_meter == want_spot

    matches = [i for i in items if is_candidate(i)]
    if len(matches) == 1:
        m = matches[0]
        return float(m["retailPrice"]), f"Matched meter {m['meterName']!r} under {m['productName']!r} ({region}, {kind})."
    return None, (
        f"{len(matches)} Retail Prices meter(s) matched node type {node_type_id!r} ({kind}) in {region} "
        f"(need exactly 1, out of {len(items)} candidate row(s) overall) -- refusing to guess."
    )


@dataclass
class NodeTypePricing:
    node_type_id: str
    node_hours: float
    on_demand_rate: Optional[float]
    on_demand_note: str
    spot_rate: Optional[float]
    spot_note: str

    @property
    def on_demand_amount(self) -> Optional[float]:
        return self.node_hours * self.on_demand_rate if self.on_demand_rate is not None else None

    @property
    def spot_amount(self) -> Optional[float]:
        return self.node_hours * self.spot_rate if self.spot_rate is not None else None

    def to_dict(self) -> dict:
        return {
            "node_type_id": self.node_type_id, "node_hours": round(self.node_hours, 3),
            "on_demand_rate_usd_per_hour": self.on_demand_rate, "on_demand_amount_usd": round(self.on_demand_amount, 4) if self.on_demand_amount is not None else None,
            "on_demand_note": self.on_demand_note,
            "spot_rate_usd_per_hour": self.spot_rate, "spot_amount_usd": round(self.spot_amount, 4) if self.spot_amount is not None else None,
            "spot_note": self.spot_note,
        }


def price_node_types(clusters: list[ClusterNodeHours], region: str, retail: RetailPriceCache) -> list[NodeTypePricing]:
    totals: dict[str, float] = {}
    for c in clusters:
        for node_type, nh in c.node_hours_by_type.items():
            totals[node_type] = totals.get(node_type, 0.0) + nh
    lines = []
    for node_type, node_hours in sorted(totals.items()):
        on_demand_rate, on_demand_note = _vm_rate(node_type, region, retail, want_spot=False)
        spot_rate, spot_note = _vm_rate(node_type, region, retail, want_spot=True)
        lines.append(NodeTypePricing(
            node_type_id=node_type, node_hours=node_hours,
            on_demand_rate=on_demand_rate, on_demand_note=on_demand_note,
            spot_rate=spot_rate, spot_note=spot_note,
        ))
    return lines


# --------------------------------------------------------------------------
# DBU premium -- permanently out of scope. See module docstring.
# --------------------------------------------------------------------------

DBU_UNAVAILABLE_NOTE = (
    "Databricks DBU (software-license) charges are NOT computed here and are PERMANENTLY out of scope "
    "for this script -- genuinely inaccessible in this environment, NOT a bug. Real per-SKU DBU "
    "consumption lives in Databricks' own system.billing.usage system table, queryable only via a SQL "
    "warehouse -- this workspace currently has (a) no Unity Catalog grant on the system.billing schema, "
    "and (b) no SQL warehouse provisioned at all to run that query even if the grant existed. Every "
    "dollar figure this script produces is a VM-INFRASTRUCTURE FLOOR ONLY -- the underlying Azure "
    "compute job clusters run on, NOT Databricks' own per-DBU software-license fee layered on top. For "
    "real production workloads the DBU premium is typically the LARGER of the two components -- treat "
    "every total below as a lower bound on the real Databricks bill, never the bill itself."
)


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------

@dataclass
class DatabricksVmCostReport:
    workspace_host: str
    period: str
    period_start_iso: str
    period_end_iso: str
    region: str
    mock: bool
    runs_fetched_raw: int
    runs_in_period: int
    runs_discarded_by_pagination_bug: int
    runs_tasks_backfilled: int
    runs_tasks_backfill_failed: int
    tasks_total: int
    tasks_skipped_upstream: int
    tasks_excluded_no_cluster_or_timing: int
    clusters: list[ClusterNodeHours] = field(default_factory=list)
    node_type_lines: list[NodeTypePricing] = field(default_factory=list)

    @property
    def tasks_contributing(self) -> int:
        return self.tasks_total - self.tasks_skipped_upstream - self.tasks_excluded_no_cluster_or_timing

    @property
    def computed_node_hours(self) -> float:
        return sum(sum(c.node_hours_by_type.values()) for c in self.clusters if c.resolution == "computed")

    @property
    def approximate_node_hours(self) -> float:
        return sum(sum(c.node_hours_by_type.values()) for c in self.clusters if c.resolution == "approximate")

    @property
    def total_node_hours(self) -> float:
        return self.computed_node_hours + self.approximate_node_hours

    @property
    def clusters_tier1_count(self) -> int:
        return sum(1 for c in self.clusters if c.resolution == "computed")

    @property
    def clusters_tier2_count(self) -> int:
        return sum(1 for c in self.clusters if c.resolution == "approximate")

    @property
    def clusters_unresolved_count(self) -> int:
        return sum(1 for c in self.clusters if c.resolution == "unavailable")

    def _total(self, attr: str) -> tuple[Optional[float], list[str]]:
        total = 0.0
        any_priced = False
        excluded: list[str] = []
        for line in self.node_type_lines:
            amount = getattr(line, attr)
            if amount is not None:
                total += amount
                any_priced = True
            else:
                excluded.append(line.node_type_id)
        return (total if any_priced or not self.node_type_lines else None), excluded

    @property
    def on_demand_total_usd(self) -> Optional[float]:
        return self._total("on_demand_amount")[0]

    @property
    def spot_total_usd(self) -> Optional[float]:
        return self._total("spot_amount")[0]

    @property
    def on_demand_excluded_node_types(self) -> list[str]:
        return self._total("on_demand_amount")[1]

    @property
    def spot_excluded_node_types(self) -> list[str]:
        return self._total("spot_amount")[1]

    def to_dict(self) -> dict:
        return {
            "workspace_host": self.workspace_host, "period": self.period,
            "period_start": self.period_start_iso, "period_end": self.period_end_iso,
            "region": self.region, "mock": self.mock,
            "diagnostics": {
                "runs_fetched_raw": self.runs_fetched_raw, "runs_in_period": self.runs_in_period,
                "runs_discarded_by_pagination_bug": self.runs_discarded_by_pagination_bug,
                "runs_tasks_backfilled_via_runs_get": self.runs_tasks_backfilled,
                "runs_tasks_backfill_failed": self.runs_tasks_backfill_failed,
                "tasks_total": self.tasks_total, "tasks_skipped_upstream_or_failed": self.tasks_skipped_upstream,
                "tasks_excluded_no_cluster_or_timing": self.tasks_excluded_no_cluster_or_timing,
                "tasks_contributing_to_node_hours": self.tasks_contributing,
            },
            "cluster_resolution": {
                "tier1_computed": self.clusters_tier1_count, "tier2_approximate": self.clusters_tier2_count,
                "unresolved": self.clusters_unresolved_count,
            },
            "clusters": [c.to_dict() for c in self.clusters],
            "node_type_pricing": [l.to_dict() for l in self.node_type_lines],
            "totals": {
                "computed_node_hours": round(self.computed_node_hours, 3),
                "approximate_node_hours": round(self.approximate_node_hours, 3),
                "total_node_hours": round(self.total_node_hours, 3),
                "on_demand_total_usd": round(self.on_demand_total_usd, 2) if self.on_demand_total_usd is not None else None,
                "on_demand_excluded_node_types": self.on_demand_excluded_node_types,
                "spot_total_usd": round(self.spot_total_usd, 2) if self.spot_total_usd is not None else None,
                "spot_excluded_node_types": self.spot_excluded_node_types,
            },
            "dbu_license_premium": {"method": "unavailable", "amount_usd": None, "note": DBU_UNAVAILABLE_NOTE},
        }


# --------------------------------------------------------------------------
# Live report
# --------------------------------------------------------------------------

def build_live_report(host: str, period: str, region: str, static_token: Optional[str], client_id: Optional[str], client_secret: Optional[str]) -> DatabricksVmCostReport:
    period_start, period_end = month_bounds(period)
    start_ms, end_ms = _epoch_ms(period_start), _epoch_ms(period_end)

    auth = DatabricksAuth(host, client_id=client_id, client_secret=client_secret, static_token=static_token)
    client = DatabricksClient(host, auth.get_token)

    runs_in_window, raw_count, discarded, backfilled, backfill_failed = client.list_job_runs(start_ms, end_ms)
    timings, tasks_total, skipped_count, excluded_count = extract_task_timings(runs_in_window)
    cluster_windows = group_cluster_windows(timings)
    resolved_specs = resolve_all_cluster_specs(client, cluster_windows)
    clusters = compute_node_hours(cluster_windows, resolved_specs)
    retail = RetailPriceCache(mock=False)
    node_type_lines = price_node_types(clusters, region, retail)

    return DatabricksVmCostReport(
        workspace_host=_normalize_host(host), period=period,
        period_start_iso=period_start.isoformat(), period_end_iso=period_end.isoformat(),
        region=region, mock=False,
        runs_fetched_raw=raw_count, runs_in_period=len(runs_in_window), runs_discarded_by_pagination_bug=discarded,
        runs_tasks_backfilled=backfilled, runs_tasks_backfill_failed=backfill_failed,
        tasks_total=tasks_total, tasks_skipped_upstream=skipped_count, tasks_excluded_no_cluster_or_timing=excluded_count,
        clusters=clusters, node_type_lines=node_type_lines,
    )


# --------------------------------------------------------------------------
# Mock -- zero network calls. MockDatabricksClient mirrors DatabricksClient's
# method signatures but is backed entirely by static Python data; every raw
# run/task/cluster/job shape below mirrors the REAL API's confirmed shape
# (see module docstring), so --mock exercises the exact same extraction/
# resolution/pricing pipeline a live run uses, not a separately hardcoded
# "pretend report".
# --------------------------------------------------------------------------

MOCK_HOST = "adb-216207406194761.1.azuredatabricks.net"


class MockDatabricksClient:
    """No `requests` import anywhere on this path. Simulates: cluster A
    Tier-1-resolvable, WITH a real clusters/get start_time/terminated_time
    supplied via the `lifecycle_overrides` constructor arg -- its node-hours
    use that real cluster-lifecycle duration (`duration_source=
    "cluster_lifecycle"`), NOT the task-timestamp window, exercising the fix;
    cluster B Tier-1-fails but same job_id as A (Tier 2a); cluster C
    Tier-1-fails, no same-job cluster, but its job's own stored spec resolves
    (Tier 2b); cluster D Tier-1-fails, no same-job cluster, no job spec (job
    deleted) -- falls back to the dominant-spec extrapolation (Tier 2c);
    cluster G Tier-1-resolves (spec-wise) to an SKU this mock Retail Prices
    fixture doesn't recognize, exercising the pricing 'unavailable' path --
    AND deliberately has NO `lifecycle_overrides` entry, simulating a
    clusters/get response missing start_time/terminated_time, exercising the
    `duration_source="tier1_missing_lifecycle_fallback"` path (Tier 1 spec
    confidence, task-timestamp duration, labeled distinctly from Tier 2);
    run H (cluster mno555) simulates the confirmed expand_tasks page-1-only
    bug (see module docstring) -- its raw /jobs/runs/list-shaped entry in
    build_mock_report has NO `tasks` key at all (as if discovered on a
    page_token-fetched page), and is only resolvable via this class's
    `get_run` (the runs/get backfill path, mirroring
    DatabricksClient.get_run) -- exercising _backfill_missing_task_runs
    end-to-end in mock mode, not just asserting the end state."""

    _CLUSTERS = {
        "0701-100000-abc111": {
            "node_type_id": "Standard_F8", "driver_node_type_id": "Standard_F8", "num_workers": 0,
            "custom_tags": {"ResourceClass": "SingleNode"},
            "azure_attributes": {"availability": "SPOT_WITH_FALLBACK_AZURE"},
        },
        "0705-140000-xyz999": {
            "node_type_id": "Standard_XYZ_Weird", "driver_node_type_id": "Standard_XYZ_Weird", "num_workers": 0,
            "custom_tags": {"ResourceClass": "SingleNode"},
            "azure_attributes": {"availability": "SPOT_WITH_FALLBACK_AZURE"},
        },
        "0706-150000-mno555": {
            "node_type_id": "Standard_F8", "driver_node_type_id": "Standard_F8", "num_workers": 0,
            "custom_tags": {"ResourceClass": "SingleNode"},
            "azure_attributes": {"availability": "SPOT_WITH_FALLBACK_AZURE"},
        },
        # "0702-...", "0703-...", "0704-..." deliberately absent -- simulates clusters/get failing
        # (expired ~30-day metadata retention), forcing each cluster into a different Tier-2 sub-path.
    }

    _JOBS = {
        888: {
            "settings": {
                "tasks": [
                    {"task_key": "ingest", "new_cluster": {
                        "node_type_id": "Standard_F8", "driver_node_type_id": "Standard_F8", "num_workers": 0,
                        "custom_tags": {"ResourceClass": "SingleNode"},
                        "azure_attributes": {"availability": "SPOT_WITH_FALLBACK_AZURE"},
                    }},
                ],
            },
        },
        # job 777 deliberately absent -- simulates the job itself having been deleted.
    }

    def __init__(self, lifecycle_overrides: Optional[dict[str, tuple[int, int]]] = None, run_task_backfills: Optional[dict[int, list[dict]]] = None):
        # cluster_id -> (real start_time_ms, real terminated_time_ms) to merge into that cluster's
        # clusters/get response -- period-dependent (computed from the mock period's own `t()`
        # helper in build_mock_report), so this can't live in the _CLUSTERS class attribute above.
        self._lifecycle_overrides = lifecycle_overrides or {}
        # run_id -> the real `tasks` array a runs/get call for that run_id should return -- period-
        # dependent (built with the mock period's own `t()` helper), mirrors the real
        # DatabricksClient.get_run backfill path exercised by _backfill_missing_task_runs.
        self._run_task_backfills = run_task_backfills or {}

    def get_cluster(self, cluster_id: str) -> tuple[Optional[dict], Optional[str]]:
        data = self._CLUSTERS.get(cluster_id)
        if data is None:
            return None, "HTTP 400 RESOURCE_DOES_NOT_EXIST: Cluster metadata retention window has expired (mock)."
        data = dict(data)
        override = self._lifecycle_overrides.get(cluster_id)
        if override is not None:
            data["start_time"], data["terminated_time"] = override
        return data, None

    def get_job(self, job_id) -> tuple[Optional[dict], Optional[str]]:
        data = self._JOBS.get(job_id)
        if data is not None:
            return data, None
        return None, "HTTP 400 RESOURCE_DOES_NOT_EXIST: Job not found, likely deleted (mock)."

    def get_run(self, run_id) -> tuple[Optional[dict], Optional[str]]:
        """Mock of the runs/get backfill path (see DatabricksClient.get_run /
        _backfill_missing_task_runs) -- returns the real `tasks` array registered for `run_id` via
        the `run_task_backfills` constructor arg, simulating expand_tasks=true's page-1-only bug
        being worked around for a run whose /jobs/runs/list-shaped entry had no `tasks` key."""
        tasks = self._run_task_backfills.get(run_id)
        if tasks is not None:
            return {"run_id": run_id, "tasks": tasks}, None
        return None, "HTTP 404 RESOURCE_DOES_NOT_EXIST: run not found (mock)."


def _mock_retail_lookup(odata_filter: str) -> list[dict]:
    f = odata_filter

    def has(*subs: str) -> bool:
        return all(s in f for s in subs)

    if has(f"armSkuName eq 'Standard_F8'", f"armRegionName eq '{DEFAULT_REGION}'"):
        return [
            {"productName": "Virtual Machines F Series", "meterName": "F8", "retailPrice": 0.376, "skuName": "Standard_F8", "armRegionName": DEFAULT_REGION, "unitOfMeasure": "1 Hour", "type": "Consumption"},
            {"productName": "Virtual Machines F Series Windows", "meterName": "F8", "retailPrice": 0.556, "skuName": "Standard_F8", "armRegionName": DEFAULT_REGION, "unitOfMeasure": "1 Hour", "type": "Consumption"},
            {"productName": "Virtual Machines F Series", "meterName": "F8 Spot", "retailPrice": 0.0752, "skuName": "Standard_F8 Spot", "armRegionName": DEFAULT_REGION, "unitOfMeasure": "1 Hour", "type": "Consumption"},
        ]
    return []  # e.g. Standard_XYZ_Weird -- a genuine "no rate found", exercising the real UNAVAILABLE pricing path


def build_mock_report(period: str, region: str = DEFAULT_REGION) -> DatabricksVmCostReport:
    period_start, period_end = month_bounds(period)
    start_ms, end_ms = _epoch_ms(period_start), _epoch_ms(period_end)
    midpoint_ms = start_ms + (end_ms - start_ms) // 2

    def t(hour_offset_from_mid: float) -> int:
        return midpoint_ms + int(hour_offset_from_mid * 3_600_000)

    # Cluster A's real clusters/get lifecycle: starts 3 min BEFORE its first task (provisioning/
    # boot -- real billed node time no task timestamp captures) and terminates 2 min AFTER its
    # last task ends (teardown) -- real duration 1.5h + 5min = 1.5833h, vs the 1.5h task window.
    # This is the duration `compute_node_hours` must use for cluster A (duration_source=
    # "cluster_lifecycle"), NOT the 1.5h task window -- exercises the fix end-to-end in mock mode.
    cluster_a_lifecycle = (t(-0.05), t(1.5 + 2 / 60.0))

    raw_runs = [
        # Run A (job 501): 2 tasks sharing cluster A -- Tier 1 resolves. Task window 08:00-09:30 =
        # 1.5h, but cluster A's REAL lifecycle (see cluster_a_lifecycle above) is 1.5833h -- node-
        # hours must reflect the real lifecycle duration, not this task window.
        {
            "run_id": 9001, "job_id": 501, "start_time": t(0.0), "end_time": t(1.5), "run_duration": 0,
            "tasks": [
                {"task_key": "extract", "start_time": t(0.0), "end_time": t(1.0), "execution_duration": 600_000,
                 "cluster_instance": {"cluster_id": "0701-100000-abc111"}, "state": {"life_cycle_state": "TERMINATED", "result_state": "SUCCESS"}},
                {"task_key": "transform", "start_time": t(0.5), "end_time": t(1.5), "execution_duration": 900_000,
                 "cluster_instance": {"cluster_id": "0701-100000-abc111"}, "state": {"life_cycle_state": "TERMINATED", "result_state": "SUCCESS"}},
            ],
        },
        # Run B (job 501, same job_id as A): cluster B, Tier 1 fails -> Tier 2a (reuse job 501's Tier-1
        # spec from cluster A). Window 2h.
        {
            "run_id": 9002, "job_id": 501, "start_time": t(2.0), "end_time": t(4.0), "run_duration": 0,
            "tasks": [
                {"task_key": "extract", "start_time": t(2.0), "end_time": t(4.0), "execution_duration": 1_800_000,
                 "cluster_instance": {"cluster_id": "0702-110000-def222"}, "state": {"life_cycle_state": "TERMINATED", "result_state": "SUCCESS"}},
            ],
        },
        # Run C (job 777): cluster C, Tier 1 fails, no same-job cluster, job 777 also gone -> Tier 2c
        # (dominant-spec extrapolation). Window 1h.
        {
            "run_id": 9003, "job_id": 777, "start_time": t(5.0), "end_time": t(6.0), "run_duration": 0,
            "tasks": [
                {"task_key": "run", "start_time": t(5.0), "end_time": t(6.0), "execution_duration": 500_000,
                 "cluster_instance": {"cluster_id": "0703-120000-ghi333"}, "state": {"life_cycle_state": "TERMINATED", "result_state": "SUCCESS"}},
            ],
        },
        # Run D (job 888): cluster D, Tier 1 fails, no same-job cluster, but job 888's own stored spec
        # resolves -> Tier 2b. Window 0.5h.
        {
            "run_id": 9004, "job_id": 888, "start_time": t(7.0), "end_time": t(7.5), "run_duration": 0,
            "tasks": [
                {"task_key": "ingest", "start_time": t(7.0), "end_time": t(7.5), "execution_duration": 200_000,
                 "cluster_instance": {"cluster_id": "0704-130000-jkl444"}, "state": {"life_cycle_state": "TERMINATED", "result_state": "SUCCESS"}},
            ],
        },
        # Run E (job 501, failed upstream): 2 tasks that never reached a cluster -- correct zero compute,
        # reported as a count, not hidden.
        {
            "run_id": 9005, "job_id": 501, "start_time": t(8.0), "end_time": t(8.0), "run_duration": 0,
            "tasks": [
                {"task_key": "downstream_a", "start_time": 0, "end_time": 0, "execution_duration": 0,
                 "state": {"life_cycle_state": "SKIPPED", "result_state": None}},
                {"task_key": "downstream_b", "start_time": 0, "end_time": 0, "execution_duration": 0,
                 "state": {"life_cycle_state": "TERMINATED", "result_state": "UPSTREAM_FAILED"}},
            ],
        },
        # Run G (job 999): cluster G, Tier 1 resolves but to an SKU this mock Retail Prices fixture
        # doesn't recognize -- exercises the pricing 'unavailable' path. Window 0.25h.
        {
            "run_id": 9006, "job_id": 999, "start_time": t(9.0), "end_time": t(9.25), "run_duration": 0,
            "tasks": [
                {"task_key": "weird_sku_job", "start_time": t(9.0), "end_time": t(9.25), "execution_duration": 100_000,
                 "cluster_instance": {"cluster_id": "0705-140000-xyz999"}, "state": {"life_cycle_state": "TERMINATED", "result_state": "SUCCESS"}},
            ],
        },
        # Run H (job 501): simulates the confirmed expand_tasks page-1-only bug (see module
        # docstring) -- deliberately has NO `tasks` key at all, as if this run was discovered on a
        # page_token-fetched page (page 2+) where expand_tasks=true silently stopped populating
        # tasks. Its cluster ("0706-150000-mno555") is Tier-1-resolvable but has no
        # lifecycle_overrides entry, so once backfilled its node-hours use the task-timestamp
        # window (duration_source="tier1_missing_lifecycle_fallback", same as cluster G) -- this
        # run exists to prove the BACKFILL itself works (real tasks only exist via
        # MockDatabricksClient.get_run), not to add a new duration-source scenario.
        {
            "run_id": 9007, "job_id": 501, "start_time": t(10.0), "end_time": t(10.5), "run_duration": 0,
            # "tasks" deliberately absent here -- see comment above.
        },
        # Run F: OUTSIDE the requested window entirely -- simulates the confirmed pagination bug (a
        # next_page_token page returning a run outside [start_ms, end_ms)). Must be discarded by the
        # post-filter, never counted toward node-hours.
        {
            "run_id": 9099, "job_id": 501, "start_time": start_ms - 999_999_999, "end_time": start_ms - 999_000_000, "run_duration": 0,
            "tasks": [
                {"task_key": "extract", "start_time": start_ms - 999_999_999, "end_time": start_ms - 999_000_000, "execution_duration": 500_000,
                 "cluster_instance": {"cluster_id": "0799-out-of-window"}, "state": {"life_cycle_state": "TERMINATED", "result_state": "SUCCESS"}},
            ],
        },
    ]

    # The real `tasks` array run H's backfill (GET /jobs/runs/get?run_id=9007, mocked via
    # MockDatabricksClient.get_run) returns -- period-dependent (uses this function's own `t()`),
    # so it can't live in a class attribute alongside _CLUSTERS/_JOBS above.
    run_h_backfilled_tasks = [
        {"task_key": "backfilled_task", "start_time": t(10.0), "end_time": t(10.5), "execution_duration": 100_000,
         "cluster_instance": {"cluster_id": "0706-150000-mno555"}, "state": {"life_cycle_state": "TERMINATED", "result_state": "SUCCESS"}},
    ]

    runs_in_window, discarded = _filter_runs_to_window(raw_runs, start_ms, end_ms)
    # Cluster G ("0705-140000-xyz999") deliberately has NO entry in lifecycle_overrides -- simulates
    # a Tier-1-resolved cluster whose clusters/get response is missing start_time/terminated_time
    # (see MockDatabricksClient's docstring), exercising duration_source=
    # "tier1_missing_lifecycle_fallback". run_task_backfills wires up run H's backfill (see above).
    client = MockDatabricksClient(
        lifecycle_overrides={"0701-100000-abc111": cluster_a_lifecycle},
        run_task_backfills={9007: run_h_backfilled_tasks},
    )
    # THE FIX, exercised in mock mode too: backfill any in-window run whose `tasks` came back
    # missing/empty via the (mocked) runs/get call -- same _backfill_missing_task_runs helper a
    # live run uses, not a separately hardcoded "pretend it's already fixed" shortcut.
    backfilled, backfill_failed = _backfill_missing_task_runs(client, runs_in_window)
    timings, tasks_total, skipped_count, excluded_count = extract_task_timings(runs_in_window)
    cluster_windows = group_cluster_windows(timings)
    resolved_specs = resolve_all_cluster_specs(client, cluster_windows)
    clusters = compute_node_hours(cluster_windows, resolved_specs)
    retail = RetailPriceCache(mock=True)
    node_type_lines = price_node_types(clusters, region, retail)

    return DatabricksVmCostReport(
        workspace_host=MOCK_HOST, period=period,
        period_start_iso=period_start.isoformat(), period_end_iso=period_end.isoformat(),
        region=region, mock=True,
        runs_fetched_raw=len(raw_runs), runs_in_period=len(runs_in_window), runs_discarded_by_pagination_bug=discarded,
        runs_tasks_backfilled=backfilled, runs_tasks_backfill_failed=backfill_failed,
        tasks_total=tasks_total, tasks_skipped_upstream=skipped_count, tasks_excluded_no_cluster_or_timing=excluded_count,
        clusters=clusters, node_type_lines=node_type_lines,
    )


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

def render_human(report: DatabricksVmCostReport) -> str:
    tag = "  [MOCK DATA]" if report.mock else "  [LIVE]"
    out = [
        f"\nDatabricks job-cluster VM-infrastructure cost estimate -- {report.workspace_host} -- {report.period} "
        f"({report.period_start_iso} to {report.period_end_iso}, region={report.region}){tag}",
        "=" * 100,
        "  VM-INFRASTRUCTURE COST ONLY -- see 'DBU PREMIUM' section at the bottom before trusting this",
        "  as a complete Databricks bill.",
        "-" * 100,
        f"  Runs fetched (raw, pre-filter):        {report.runs_fetched_raw}",
        f"  Runs in requested period:              {report.runs_in_period}",
        f"  Runs discarded (pagination-bug filter): {report.runs_discarded_by_pagination_bug}",
        f"  Runs backfilled (tasks via runs/get):   {report.runs_tasks_backfilled}  (expand_tasks=true only actually populates `tasks` on page 1 -- confirmed live bug, see module docstring)",
        f"  Runs backfill FAILED (tasks still missing): {report.runs_tasks_backfill_failed}",
        f"  Tasks total:                           {report.tasks_total}",
        f"    contributing to node-hours:          {report.tasks_contributing}",
        f"    SKIPPED / UPSTREAM_FAILED:            {report.tasks_skipped_upstream}  (never reached a cluster -- correct zero compute, not a gap)",
        f"    excluded (no cluster/usable timing):  {report.tasks_excluded_no_cluster_or_timing}",
        "-" * 100,
        f"  Clusters resolved Tier 1 (computed):    {report.clusters_tier1_count}",
        f"  Clusters resolved Tier 2 (approximate):  {report.clusters_tier2_count}",
        f"  Clusters unresolved (excluded):          {report.clusters_unresolved_count}",
        "=" * 100,
        "  CLUSTER-BY-CLUSTER BREAKDOWN",
    ]
    for c in sorted(report.clusters, key=lambda x: x.cluster_id):
        label = {"computed": "TIER1/COMPUTED", "approximate": "TIER2/APPROX ", "unavailable": "UNAVAILABLE  "}.get(c.resolution, c.resolution.upper())
        node_hours_str = ", ".join(f"{nt}={nh:.2f}nh" for nt, nh in sorted(c.node_hours_by_type.items())) or "(none -- excluded)"
        out.append(f"  [{label}] {c.cluster_id:<28} jobs={c.job_ids} tasks={c.task_count} hours={c.hours:.2f} {node_hours_str}")
        for wrapped in (c.note[i:i + 92] for i in range(0, len(c.note), 92)):
            out.append(f"               {wrapped}")
    out.append("=" * 100)
    out.append("  NODE-TYPE PRICING (live Azure Retail Prices API, region=%s)" % report.region)
    for line in report.node_type_lines:
        od = f"${line.on_demand_amount:,.2f}" if line.on_demand_amount is not None else "-- N/A --"
        sp = f"${line.spot_amount:,.2f}" if line.spot_amount is not None else "-- N/A --"
        out.append(f"  {line.node_type_id:<24} {line.node_hours:>8.2f} node-hours   on-demand: {od:>12}   spot: {sp:>12}")
        out.append(f"      on-demand: {line.on_demand_note}")
        out.append(f"      spot:      {line.spot_note}")
    out.append("-" * 100)
    out.append(f"  Computed (Tier 1) node-hours:    {report.computed_node_hours:.2f}")
    out.append(f"  Approximate (Tier 2) node-hours: {report.approximate_node_hours:.2f}")
    out.append(f"  TOTAL node-hours:                {report.total_node_hours:.2f}  (blend above -- see per-cluster tiers for which portion is which)")
    out.append("=" * 100)

    od_total = report.on_demand_total_usd
    sp_total = report.spot_total_usd
    od_str = f"${od_total:,.2f}" if od_total is not None else "-- N/A --"
    sp_str = f"${sp_total:,.2f}" if sp_total is not None else "-- N/A --"
    out.append(f"  ESTIMATED RANGE: on-demand-priced total {od_str}  <->  Spot-priced total {sp_str}")
    out.append("  These clusters run with Spot-with-fallback availability -- actual cost likely falls")
    out.append("  somewhere in this range, since this script cannot know from the data available to it")
    out.append("  how much of the real runtime was actually served by Spot capacity vs. fell back to")
    out.append("  on-demand. Never collapse this into one blended number.")
    if report.on_demand_excluded_node_types:
        out.append(f"  on-demand total EXCLUDES node type(s) with no unambiguous rate: {report.on_demand_excluded_node_types}")
    if report.spot_excluded_node_types:
        out.append(f"  spot total EXCLUDES node type(s) with no unambiguous rate: {report.spot_excluded_node_types}")
    out.append("=" * 100)
    out.append("  DBU (SOFTWARE-LICENSE) PREMIUM: UNAVAILABLE -- PERMANENTLY OUT OF SCOPE")
    for wrapped in (DBU_UNAVAILABLE_NOTE[i:i + 96] for i in range(0, len(DBU_UNAVAILABLE_NOTE), 96)):
        out.append(f"  {wrapped}")
    out.append("=" * 100)

    if report.mock:
        out.append("\nAll figures above are synthetic (--mock). No real Databricks/Azure data was queried (zero network calls).")
    else:
        out.append("\nLive run. Every $ figure above is real node-hours x a live Retail Prices API rate. This is a")
        out.append("VM-infrastructure floor, NOT the real Databricks bill -- see the DBU section above.")
    return "\n".join(out)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main():
    load_dotenv()

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--period", default=None, help="YYYY-MM. Default: last calendar month relative to today.")
    parser.add_argument("--mock", action="store_true", help="force synthetic data, zero network calls, ignore all env vars")
    parser.add_argument("--json", action="store_true", help="machine-readable JSON output instead of a table")
    parser.add_argument("--region", default=DEFAULT_REGION, help=f"Azure Retail Prices armRegionName. Default: {DEFAULT_REGION} (this workspace's confirmed region).")
    parser.add_argument("--host", default=None, help="Databricks workspace host. Falls back to DATABRICKS_HOST env var.")
    args = parser.parse_args()

    period = args.period or default_period()
    if not PERIOD_RE.match(period):
        sys.exit(f"--period must look like YYYY-MM, got: {period!r}")

    if args.mock:
        report = build_mock_report(period, args.region)
    else:
        host = args.host or os.environ.get("DATABRICKS_HOST")
        if not host:
            sys.exit(
                "DATABRICKS_HOST is not set and --host was not passed.\n"
                "Either set it (e.g. in a .env file -- see .env.example) or pass --host, or use --mock "
                "to run against synthetic data."
            )
        static_token = os.environ.get("DATABRICKS_TOKEN") or None
        client_id = os.environ.get("DATABRICKS_CLIENT_ID") or None
        client_secret = os.environ.get("DATABRICKS_CLIENT_SECRET") or None
        if not static_token and not (client_id and client_secret):
            sys.exit(
                "No credentials available: set DATABRICKS_TOKEN (a static PAT/OAuth token), or BOTH "
                "DATABRICKS_CLIENT_ID and DATABRICKS_CLIENT_SECRET (a service principal's OAuth "
                "client-credentials pair) -- see .env.example. Or pass --mock to run against synthetic "
                "data."
            )

        try:
            import requests  # noqa: F401
        except ImportError:
            sys.exit(
                "Live mode needs the `requests` package, not installed in this environment.\n"
                "Run: pip install requests\n"
                "(--mock mode needs nothing beyond the standard library.)"
            )

        try:
            report = build_live_report(host, period, args.region, static_token, client_id, client_secret)
        except DatabricksUsageError as e:
            sys.exit(f"\n{e}\n")
        except Exception as e:  # anything unforeseen (network error, bad JSON, ...) -- still not zero
            sys.exit(f"\nUnexpected failure querying Databricks/Azure: {type(e).__name__}: {e}\n")

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_human(report))


if __name__ == "__main__":
    main()
