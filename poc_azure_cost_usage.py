#!/usr/bin/env python3
"""
Sonic Azure Usage & Cost -- Proof of Concept
============================================

STATUS: proof of concept, not production code.

LIVE-VERIFIED (2026-07-20): every code path below (resource discovery, ARM GETs, Azure Monitor
metric queries, Activity Log queries, Log Analytics Query API, and the Retail Prices API) was
actually exercised against the real subscription this script targets, using an ambient `az login`
session available in the dev environment at the time -- not just reasoned about. That live pass
caught and fixed several real bugs the "verified against current Microsoft docs" research alone
did not surface: a stale PostgreSQL Flexible Server API version (400 NoRegisteredProviderFound),
Azure Monitor's Metrics API rejecting two metric names requested together in one call for both
Function Apps and (in an earlier manual check) would have affected Azure OpenAI too, BlobCapacity's
1-hour (not 1-day) maximum supported time grain, a 8MB response-size cap hit by an unbounded
per-minute-granularity Transactions query, and ARM's `location` property being inconsistently
formatted across providers ("Central India" vs "centralindia" for the same physical region on the
same subscription) which silently broke Retail Prices region matching until normalized. See git
history / the fixes themselves for detail; this note exists so nobody mistakes "verified against
docs" for "verified against the actual API," which turned out not to be the same thing here.

SECOND LIVE PASS (2026-07-20, same day): added Standalone Virtual Machines, AKS node-pool VMs, AKS
control-plane tier, Container Apps (previously out of scope), and the Azure AI Foundry Agents-API
sub-resource fix -- categories 9-12 and the Category 4 update below. Also live-tested and confirmed:
the Agents API project sub-resource's metrics need dimension `ModelName`, NOT `ModelDeploymentName`
(the latter 400s -- "does not support requested dimension combination"); the project resource's own
path segment can contain a literal space ('Sonic Agent') and `requests` handles the percent-encoding
correctly; Activity Log genuinely returns ZERO start/deallocate events for every VM in this
subscription for period 2026-06 despite being fully inside the 90-day retention window (a real
"never toggled this period", not a query failure); and Azure Container Apps' Consumption-plan
Retail Prices meters are 'Standard vCPU Active Usage' / 'Standard Memory Active Usage' (Active) vs
'... Idle Usage' (Idle) -- confirmed these differ for vCPU (8x) but were IDENTICAL for Memory in
this region snapshot, which does not by itself prove they're always identical elsewhere/over time.

WHY THIS SCRIPT WAS REWRITTEN (2026-07-20)
-------------------------------------------
The previous version of this script called Azure's Cost Management Query API
to get a pre-computed dollar cost for this subscription. That API is now
CONFIRMED DEAD for this subscription -- empirically re-verified live today:
every call (grouped by resource group, ungrouped, June 2026, July 2026
month-to-date) returns HTTP 200 with `rows: []`, for a subscription actively
running 238 real resources. This matches Microsoft's own documented
limitation that "Microsoft Azure Sponsorship" offer-type subscriptions are
not supported by Cost Management -- not a permissions problem, not
transient, not fixable from this side (see notes.md #1 for the original
2026-07-17 finding this reconfirms).

THE NEW APPROACH
-----------------
Nothing here reads a pre-computed dollar figure from Azure at all anymore.
Instead, for each resource this script knows how to price:

  1. Pull the resource's real USAGE/CONSUMPTION signal via Azure Monitor
     (a completely separate telemetry pipeline from Cost Management,
     unaffected by the billing-offer-type restriction) or, where usage isn't
     the billing driver (e.g. purely time-based SKUs), via the resource's own
     ARM properties (SKU, creation time).
  2. Get a live unit price for that exact SKU/meter/region from Azure's
     public Retail Prices API (https://prices.azure.com/api/retail/prices,
     no auth needed), never a hardcoded number.
  3. Multiply. Cache each distinct Retail Prices lookup in-process so a
     run never re-queries the same meter twice.

Auth for every Azure Monitor/ARM call is the same DefaultAzureCredential +
https://management.azure.com/.default scope this script already used before
this rewrite. RBAC needed is "Monitoring Reader" at minimum -- a DIFFERENT,
separate permission from whatever Cost Management needed (and irrelevant to
why Cost Management is dead here; this isn't a permissions workaround, it's
a genuinely different, unaffected telemetry pipeline). The Log Analytics
category below needs a SECOND token, for a different audience/scope
(https://api.loganalytics.io/.default) -- see LogAnalyticsQueryClient.

THIS PoC's CORE HONESTY PRINCIPLE (read this before trusting any number below)
-------------------------------------------------------------------------------
A category is either computed from real data, or it explicitly says why not.
Never a silent $0.00 that looks like a real answer. Every line this script
prints carries one of exactly four labels:

  COMPUTED     -- real ARM/Monitor data, matched to exactly one unambiguous
                  Retail Prices meter, multiplied out. Includes genuine
                  measured zeros (e.g. a metric that legitimately returned
                  zero this period) -- those are labeled COMPUTED too, with
                  a note saying so, specifically so they're never confused
                  with an unlabeled/silent zero.
  ASSUMED      -- the usage/existence quantity itself involved an assumption
                  this script could not independently confirm (e.g. no
                  systemData.createdAt on the resource, so "existed for the
                  whole period" is assumed rather than measured; or a
                  PostgreSQL server's Activity Log query for stop/start
                  events failed or returned nothing, so "always-on" is
                  assumed, not confirmed).
  APPROXIMATE  -- the underlying quantity is real and measured, but the
                  pricing/attribution model itself has a known, disclosed
                  imprecision (e.g. Static Web Apps bandwidth billing metric
                  is not officially confirmed by Microsoft's docs; Blob
                  Storage transaction pricing here assumes one access tier
                  for all operations on the account).
  UNAVAILABLE  -- no defensible number can be produced at all, and this
                  script says exactly why (a metric Microsoft's own docs say
                  doesn't exist for this configuration; a Retail Prices
                  filter that returned zero or too many candidate meters to
                  pick from safely; required credentials that are genuinely
                  not configured in this environment, e.g. Databricks DBU
                  consumption gated behind DATABRICKS_HOST/DATABRICKS_TOKEN).

RESOURCE CATEGORIES THIS PoC KNOWS HOW TO PRICE
-------------------------------------------------
  1. Azure Cache for Redis (Microsoft.Cache/redis) and Azure Managed Redis /
     Redis Enterprise (Microsoft.Cache/redisEnterprise) -- purely time-based:
     tier-hourly-rate x hours the resource existed this period. SKU from ARM
     GET (properties.sku for classic, top-level sku for redisEnterprise);
     existence window from systemData.createdAt, or ASSUMED full-period if
     absent.
  2. PostgreSQL Flexible Server -- SKU from ARM GET. Storage: Monitor metric
     storage_used (Bytes, Average) x $/GB-month, prorated. Compute hours:
     ASSUMED full-period running UNLESS the subscription's Activity Log shows
     explicit .../flexibleServers/stop|start/action events for this
     resource, in which case hours are reconciled from them (COMPUTED). If
     the Activity Log query itself fails (e.g. past its 90-day retention
     window, or a permissions gap), that's surfaced as ASSUMED, not silently
     presented as confirmed.
  3. Storage accounts (Blob) -- Monitor metrics BlobCapacity (Bytes, Average,
     dimension Tier) and Transactions (Count, Total, dimensions ResponseType/
     ApiName, filtered to ResponseType eq 'Success', split read-ish vs
     write-ish by ApiName prefix) x the matching Retail Prices tier/
     redundancy rate. Transaction cost is APPROXIMATE (assumes the account's
     default access tier prices every operation; the Transactions metric
     doesn't reveal per-blob tier overrides).
  4. Azure AI Foundry / Azure OpenAI -- Monitor metrics
     ProcessedPromptTokens/GeneratedTokens (Total, dimension
     ModelDeploymentName) x the matching model's Retail Prices input/output
     rate ("classic" path). FIXED 2026-07-20 (previously a KNOWN GAP): ALSO
     queries every .../accounts/{account}/projects/{project} sub-resource
     found on the account (Azure AI Foundry Agents API) for
     AgentInputTokens/AgentOutputTokens (dimension ModelName, NOT
     ModelDeploymentName -- confirmed live the latter 400s on these two
     metrics specifically), priced the same way, in ADDITION to the classic
     path (an account can plausibly have both kinds of usage at once). If
     BOTH paths are genuinely checked and BOTH come back zero, that's a real
     COMPUTED $0.00 (measured zero, both ways) -- this is explicitly
     distinguished from either path's query itself failing (still
     UNAVAILABLE, KNOWN GAP). (`sonic-agent`, resource group `sonic`, region
     East US -- note this account is in a different region from most of the
     rest of this subscription's footprint; its one real project,
     `Sonic Agent`, created 2025-08-06, had confirmed zero Agent-API usage in
     the periods this PoC has been live-tested against so far.)
  5. App Service Plans (serverFarms) -- purely sku.name/tier/capacity via ARM
     GET x hours in period x the matching Retail Prices rate. No metrics
     needed -- existence = billing. EXCEPTION, confirmed live 2026-07-20: a
     Y1/Consumption or Flex Consumption Function App plan's sku.tier reports
     as "Dynamic"/"FlexConsumption", which has NO per-hour serverFarm charge
     at all -- reported as a real, COMPUTED $0.00 (not UNAVAILABLE), since
     that plan's entire cost is metered via category 6 instead.
  6. Function Apps, Consumption plan (Microsoft.Web/sites, kind contains
     "functionapp") -- checks kind/properties.reserved FIRST. Microsoft's
     own docs state FunctionExecutionCount/FunctionExecutionUnits "aren't
     available when your function app runs on Linux in a Consumption plan."
     If Linux, this is UNAVAILABLE, explicitly, without ever querying (and
     silently getting/reporting a zero). Windows Consumption apps: GB-seconds
     (FunctionExecutionUnits in MB-ms / 1,024,000) and execution count are
     treated as app-level totals already (not summed per-function).
  7. Static Web Apps -- flat tier price (Free=$0, Standard=$9/mo, prorated)
     from the Retail Prices API; SKU/tier via ARM GET. Static Web Apps has NO
     pricing at all in some regions (confirmed live 2026-07-20: Central India
     returns zero rows) -- this script tries a documented fallback region
     rather than silently failing, and says so when it does. Bandwidth
     overage (BytesSent metric) is labeled APPROXIMATE: Microsoft's docs
     don't confirm whether BytesSent (origin) or CDN-edge bandwidth is what's
     actually billed.
  8. Log Analytics workspaces -- NOT via the Metrics API (no GB-ingestion
     metric exists there). Instead runs a Kusto query against the
     workspace's own Usage table via the Log Analytics Query API (a
     DIFFERENT token audience/scope than ARM -- see LogAnalyticsQueryClient),
     sums billable daily GB, x the Retail Prices pay-as-you-go ingestion rate.
  9. Standalone Virtual Machines (Microsoft.Compute/virtualMachines) -- ADDED
     2026-07-20, the single biggest previously-missing cost category. SKU
     (properties.hardwareProfile.vmSize) and OS
     (properties.storageProfile.osDisk.osType -- Windows carries a real
     ~$0.37/hr surcharge for common SKUs, so this is checked, never assumed)
     come from a plain ARM GET; hourly rate matched via Retail Prices'
     `armSkuName` field (an EXACT match to ARM's vmSize, far more reliable
     than parsing productName/skuName combos the way PostgreSQL has to).
     Billed hours come from the ACTIVITY LOG's start/deallocate events, NEVER
     from Monitor metrics -- Microsoft's own docs warn against using metrics
     as a power-state proxy (a deallocated VM just stops emitting data
     points, indistinguishable from a monitoring gap). If the Activity Log
     query returns zero events, this script distinguishes (in the note text)
     "genuinely no stop/start events found, confirmed within the 90-day
     retention window" from "the requested period predates that window, so
     the log can't confirm power state at all" -- both render ASSUMED
     full-period, but for different, explicitly stated reasons; a query
     exception is a third, separate ASSUMED reason.
  10. AKS node-pool VMs -- ADDED 2026-07-20. Exactly the same billing model
      as category 9, applied to the VMSS instances
      (Microsoft.Compute/virtualMachineScaleSets/{vmss}/virtualMachines/{id})
      living inside an AKS cluster's `MC_*` node resource group (discovered
      via the cluster's own properties.nodeResourceGroup, NOT guessed from a
      naming convention). Reuses calc_vm_line verbatim; only the
      resource_type/category_label differ so the report shows which
      cluster/pool a given VM billing line came from.
  11. AKS control-plane tier (Microsoft.ContainerService/managedClusters) --
      ADDED 2026-07-20. sku.tier is a TOP-LEVEL property (not nested under
      properties). Free tier has NO control-plane charge at all -- reported
      as a real COMPUTED $0.00, not UNAVAILABLE. Standard/Premium are flat
      hourly rates, live-matched against the Retail Prices API's 'Standard
      Uptime SLA' meter (confirmed still $0.10/hr, not assumed from prior
      research) plus, for Premium, the 'Standard Long Term Support' add-on
      meter -- that Premium COMBINATION specifically is this PoC's
      interpretation of Microsoft's pricing model, NOT live-verified against
      a real Premium-tier cluster (this subscription has none; both real
      clusters found here are Free tier).
  12. Container Apps -- billed vCPU/GiB-seconds (Consumption plan). ADDED
      2026-07-20, ATTEMPTED for the first time (previously fully out of
      scope, see old category 9 below). Real Replicas Monitor metric
      (average active-replica count) x configured cpu/memory per replica
      (read from the app's own ARM resource, summed across containers) x
      seconds in period. Always labeled APPROXIMATE, priced entirely at the
      ACTIVE-usage Consumption rate (never the lower Idle rate) as an
      explicit UPPER BOUND: the Replicas metric reports total running-
      replica-count only and cannot distinguish time spent actively
      processing requests from time spent idle (scaled up but not serving
      traffic), which real Azure Container Apps billing prices differently --
      this PoC does not have a way to split that from Monitor metrics alone,
      and says so in the line's note rather than presenting a falsely
      precise number.

  13. EXPLICITLY OUT OF SCOPE for this PoC iteration -- surfaced as a loud
      UNAVAILABLE line in every run (never silently omitted). Container Apps
      moved OUT of this list on 2026-07-20 (see category 12 above, now
      attempted for real):
       - Azure Databricks DBU consumption: BUILD-ONLY as of 2026-07-20 --
         fetch_databricks_dbu_usage actually implements the Statement
         Execution API call against Databricks' own `system.billing.usage`
         system table (a completely separate auth domain from Azure
         Monitor/ARM), gated behind two NEW env vars, DATABRICKS_HOST and
         DATABRICKS_TOKEN, that genuinely are not available in this dev
         environment -- so it reliably renders UNAVAILABLE with an explicit
         "which env var is missing" note. Even if both were set, this PoC
         does not yet convert the returned DBU quantities into a dollar
         figure (Databricks' own DBU list prices aren't in Azure's Retail
         Prices API, and this iteration deliberately does not guess/hardcode
         them without a real workspace to verify against).

CREDENTIALS / LIVE MODE
------------------------
Reads a `.env` file in the working directory if present (no python-dotenv
dependency -- see load_dotenv() below, copied verbatim from
poc_org_cost_allocation.py). Real environment variables always win over the
file. Copy .env.example to .env and fill in what you have.

  AZURE_SUBSCRIPTION_ID     REQUIRED for any live run (or pass
                            --subscription-id). No default -- refuses to
                            guess a subscription id.

  AZURE_TENANT_ID           Optional, as a group: a service principal's
  AZURE_CLIENT_ID           credentials. DefaultAzureCredential tries them
  AZURE_CLIENT_SECRET       first, then falls back automatically to an
                            existing `az login` session. Leave all three
                            blank to rely on `az login` instead.

  AZURE_RESOURCE_GROUP_FILTER   Optional, comma-separated resource group
                            names. If set, only these RGs are scanned
                            (faster iteration); if unset, the whole
                            subscription is scanned via ARM's subscription-
                            wide resources-list endpoint -- no need to
                            enumerate every resource group by hand.

  DATABRICKS_HOST           Optional, as a pair (ADDED 2026-07-20): gates the
  DATABRICKS_TOKEN          Azure Databricks DBU-consumption line only (see
                            category 13 above / fetch_databricks_dbu_usage).
                            Neither is available in this dev environment, so
                            that line always renders UNAVAILABLE right now,
                            explicitly naming which of the two is missing --
                            every OTHER category still runs normally either
                            way. Databricks' own auth domain, NOT an Azure AD
                            credential, even though the workspace runs on Azure.

  (live mode needs `pip install azure-identity requests`; --mock mode needs
  nothing beyond the standard library and makes ZERO network calls -- see
  RetailPriceCache/_mock_retail_lookup below.)

Usage:
  python poc_azure_cost_usage.py --mock

  python poc_azure_cost_usage.py --subscription-id 464c033f-...-7dcf8a2fbd4a \\
      --period 2026-06

  python poc_azure_cost_usage.py --json --mock

  python poc_azure_cost_usage.py --resource-group sonicdashboard-prod \\
      --resource-group sonic --mock
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import sys
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Optional


# --------------------------------------------------------------------------
# .env loading -- minimal, dependency-free. Real env vars always win.
# Copied verbatim from poc_org_cost_allocation.py so both PoCs behave
# identically; do not let the two drift apart.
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


def default_period() -> str:
    """Last calendar month relative to today, as YYYY-MM."""
    today = date.today()
    first_of_this_month = today.replace(day=1)
    last_month_end = first_of_this_month - timedelta(days=1)
    return last_month_end.strftime("%Y-%m")


def month_bounds(period: str) -> tuple[datetime, datetime]:
    """(start, end_exclusive) as timezone-aware UTC datetimes for `period`
    (YYYY-MM) -- end_exclusive is the first instant of the FOLLOWING month,
    which is what both hour-math and Azure Monitor's timespan parameter want
    (unlike the old Cost Management timePeriod.to, which wanted the last
    second of the last day -- that convention is gone along with Cost
    Management itself)."""
    if not PERIOD_RE.match(period):
        raise ValueError(f"--period must look like YYYY-MM, got: {period!r}")
    year, month = (int(p) for p in period.split("-"))
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    end = datetime(year + 1, 1, 1, tzinfo=timezone.utc) if month == 12 else datetime(year, month + 1, 1, tzinfo=timezone.utc)
    return start, end


# spec 003 BC3 (specs/003-daily-granularity-and-llm-vendor-split/), plan.md C5
# "DG-AZ-DAYGRAIN Option 5a" -- a narrow, additive period-MATH-only extension
# of this script's entry point, in the same scoped spirit as AC5's execution-
# strategy exception (spec 002 Dependencies item 9: "architect is free to wrap
# or call poc_azure_cost_usage.py's two real entry points as needed"; plan
# 003's C5 explicitly calls for "generalizing the Azure POC's month_bounds/
# entry point to accept a [day, day+1) window"). Zero change to PERIOD_RE,
# month_bounds, or any fetch_*/calc_*/pricing/discovery/honesty logic --
# every existing (month) caller of build_live_report/month_bounds is
# byte-for-byte unaffected; this only ADDS a second, day-shaped period format
# build_live_report will also accept.
DAY_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")


def day_bounds(period: str) -> tuple[datetime, datetime]:
    """(start, end_exclusive) as timezone-aware UTC datetimes for a single
    calendar day `period` (YYYY-MM-DD) -- end_exclusive is midnight UTC the
    following day, the day-grain analogue of `month_bounds`'s end-exclusive
    convention (same reasoning: Azure Monitor's timespan parameter and this
    script's own hour-math both want a half-open [start, end) window)."""
    if not DAY_RE.match(period):
        raise ValueError(f"day period must look like YYYY-MM-DD, got: {period!r}")
    year, month, day = (int(p) for p in period.split("-"))
    start = datetime(year, month, day, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    return start, end


def period_bounds(period: str) -> tuple[datetime, datetime]:
    """Generalized entry point `build_live_report` calls: dispatches on the
    SHAPE of `period` alone -- `YYYY-MM` -> `month_bounds` (whole calendar
    month, unchanged behavior for every existing caller); `YYYY-MM-DD` ->
    `day_bounds` (a single day, [day, day+1)), added for spec 003 BC3's
    per-day single-window scan. Raises the same `ValueError` shape either
    underlying function would for a value matching neither pattern."""
    if PERIOD_RE.match(period):
        return month_bounds(period)
    if DAY_RE.match(period):
        return day_bounds(period)
    raise ValueError(f"period must look like YYYY-MM or YYYY-MM-DD, got: {period!r}")


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_region(location: str) -> str:
    """ARM's `location` property is NOT consistently normalized across
    resource providers -- confirmed live 2026-07-20: PostgreSQL Flexible
    Server returns the display name ('Central India') while Storage accounts
    on the SAME subscription return the normalized slug ('centralindia') for
    the identical physical region. The Retail Prices API's armRegionName
    filter needs the slug form -- this normalizes any ARM location value to
    it (lowercase, alphanumeric only) before it's ever used to build a
    Retail Prices $filter, so every category is protected from this
    inconsistency rather than only the ones tested live so far."""
    return re.sub(r"[^a-z0-9]", "", location.lower())


def _odata_escape(value: str) -> str:
    """Escape a string for safe interpolation into a single-quoted OData
    filter literal ('...') by doubling any embedded single quotes, per the
    OData string-literal escaping rule. Every other filter input in this file
    is sanitized before interpolation (e.g. _normalize_region() strips
    location strings down to alphanumeric-only), but a resourceUri/resource-id
    can't be normalized that way without corrupting the identifier itself --
    this escapes rather than strips, so the value stays intact but can no
    longer break out of the quoted literal."""
    return value.replace("'", "''")


def _parse_arm_datetime(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def hours_of_overlap(period_start: datetime, period_end: datetime, existed_from: Optional[datetime]) -> float:
    """Hours of overlap between [period_start, period_end) and
    [existed_from or period_start, period_end). Never negative. existed_from
    being None means "unknown" -- callers decide whether that makes the
    result ASSUMED rather than COMPUTED, this function just does the math."""
    start = max(period_start, existed_from) if existed_from else period_start
    if period_end <= start:
        return 0.0
    return (period_end - start).total_seconds() / 3600.0


def reconcile_running_hours_from_activity_log(
    events: list[dict], period_start: datetime, period_end: datetime, default_state_running: bool = True
) -> float:
    """events: Activity Log entries already filtered to stop/start operations
    on one resource. Walks them in chronological order, toggling a running/
    stopped state, and sums hours spent 'running' within [period_start,
    period_end). default_state_running is the assumed state at period_start
    -- a window-scoped Activity Log query can't see what happened before the
    window, so a server that was running continuously before the window and
    is never toggled inside it is treated as running throughout (this is a
    simplification, not a hard guarantee -- see the ASSUMED/COMPUTED
    labeling this feeds into in calc_postgres_lines). Also reused by
    calc_vm_line (Virtual Machines / AKS node-pool VMSS instances) -- those
    resources report a "stop" as .../deallocate/action rather than
    .../stop/action, hence checking both suffixes rather than just one."""
    toggles: list[tuple[datetime, bool]] = []
    for e in events:
        op = e.get("operationName", {})
        op_value = op.get("value") if isinstance(op, dict) else op
        ts_raw = e.get("eventTimestamp")
        if not ts_raw or not op_value:
            continue
        ts = _parse_arm_datetime(ts_raw)
        if ts is None:
            continue
        if op_value.endswith("/stop/action") or op_value.endswith("/deallocate/action"):
            toggles.append((ts, False))
        elif op_value.endswith("/start/action"):
            toggles.append((ts, True))
    toggles.sort(key=lambda t: t[0])

    running = default_state_running
    cursor = period_start
    total_seconds = 0.0
    for ts, new_state in toggles:
        ts = max(period_start, min(ts, period_end))
        if running:
            total_seconds += (ts - cursor).total_seconds()
        cursor = ts
        running = new_state
    if running:
        total_seconds += (period_end - cursor).total_seconds()
    return max(total_seconds, 0.0) / 3600.0


# --------------------------------------------------------------------------
# Data model -- see the module docstring's "core honesty principle" for what
# each `method` value means. Every category-producing function returns one
# or more of these; nothing downstream ever collapses them into a bare number.
# --------------------------------------------------------------------------

@dataclass
class UsageCostLine:
    resource_name: str
    resource_group: str
    resource_type: str
    category: str
    method: str  # "computed" | "approximate" | "assumed" | "unavailable"
    amount_usd: Optional[float]  # None iff method == "unavailable"
    note: str = ""

    def render(self) -> str:
        label = {"computed": "COMPUTED", "approximate": "APPROX", "assumed": "ASSUMED", "unavailable": "N/A"}.get(
            self.method, self.method.upper()
        )
        amt = f"${self.amount_usd:,.4f}" if self.amount_usd is not None else "--"
        header = f"  [{label:<10}] {self.resource_name:<36} {self.category:<42} {amt:>14}"
        note = self.note
        wrapped = []
        while note:
            wrapped.append(note[:104])
            note = note[104:]
        body = "\n".join(f"               {w}" for w in wrapped)
        return header + ("\n" + body if body else "")

    def to_dict(self) -> dict:
        return {
            "resource_name": self.resource_name,
            "resource_group": self.resource_group,
            "resource_type": self.resource_type,
            "category": self.category,
            "method": self.method,
            "amount_usd": round(self.amount_usd, 4) if self.amount_usd is not None else None,
            "note": self.note,
        }


@dataclass
class UsageCostReport:
    subscription_id: str
    period: str
    period_start: str
    period_end: str
    mock: bool
    lines: list[UsageCostLine] = field(default_factory=list)

    @property
    def known_total(self) -> float:
        """Sum of every non-UNAVAILABLE line (computed + approximate +
        assumed). Deliberately excludes UNAVAILABLE lines -- summing None as
        0 would silently understate the real total and make an unavailable
        category invisible in the one number most likely to get skimmed."""
        return sum(l.amount_usd for l in self.lines if l.amount_usd is not None)

    def to_dict(self) -> dict:
        by_method: dict[str, int] = {}
        for l in self.lines:
            by_method[l.method] = by_method.get(l.method, 0) + 1
        return {
            "subscription_id": self.subscription_id,
            "period": self.period,
            "period_start": self.period_start,
            "period_end": self.period_end,
            "mock": self.mock,
            "line_count": len(self.lines),
            "line_count_by_method": by_method,
            "known_total_usd": round(self.known_total, 2),
            "lines": [l.to_dict() for l in self.lines],
        }


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------

class AzureUsageError(Exception):
    """Base class for this script's own errors."""


class AzureAuthError(AzureUsageError):
    """Failed to obtain an Azure AD token for some scope."""


# --------------------------------------------------------------------------
# Azure auth -- one credential object, reused for both token scopes this
# script needs. "Pure live": callers must not construct this in mock mode.
# --------------------------------------------------------------------------

ARM_SCOPE = "https://management.azure.com/.default"
LOG_ANALYTICS_SCOPE = "https://api.loganalytics.io/.default"


class AzureAuth:
    def __init__(self):
        self._credential = None
        # Guards the lazy-construction below only (double-checked locking) -- build_live_report
        # (2026-07-21 concurrency fix) shares ONE AzureAuth/token_provider across every worker
        # thread's ARMClient/LogAnalyticsQueryClient, and _get_token() below calls self._cred()
        # on every single ARM/Monitor request from any thread. Without this lock, two threads
        # racing on the very first call could each construct a separate DefaultAzureCredential
        # (wasteful, and DefaultAzureCredential's own credential-chain probing is not free).
        # DefaultAzureCredential.get_token() itself is documented by azure-identity as safe to
        # call concurrently from multiple threads once constructed -- only the construction here
        # needed a guard.
        self._cred_lock = threading.Lock()

    def _cred(self):
        if self._credential is None:
            with self._cred_lock:
                if self._credential is None:  # re-check: another thread may have won the race
                    from azure.identity import DefaultAzureCredential

                    self._credential = DefaultAzureCredential()
        return self._credential

    def token_provider(self, scope: str) -> Callable[[], str]:
        def _get_token() -> str:
            try:
                return self._cred().get_token(scope).token
            except Exception as e:  # azure-identity raises several distinct types here
                raise AzureAuthError(
                    f"Failed to obtain an Azure AD token for scope {scope!r} via DefaultAzureCredential "
                    f"({type(e).__name__}: {e}). DefaultAzureCredential tries AZURE_CLIENT_ID/"
                    f"AZURE_TENANT_ID/AZURE_CLIENT_SECRET (a service principal) first, then falls back "
                    f"to an existing `az login` session. Set those three env vars (see .env.example) or "
                    f"run `az login`."
                ) from e

        return _get_token


# --------------------------------------------------------------------------
# ARM + Azure Monitor client. Azure Monitor's Metrics API is exposed as a
# sub-path under the target resource's own ARM ID and authenticated with the
# SAME management-scope token as any other ARM call -- not a separate client.
# "Pure live": every method assumes a real token_provider.
# --------------------------------------------------------------------------

ARM_BASE_URL = "https://management.azure.com"

RESOURCES_LIST_API_VERSION = "2021-04-01"
REDIS_API_VERSION = "2023-08-01"
REDIS_ENTERPRISE_API_VERSION = "2023-11-01"
POSTGRES_FLEXIBLE_API_VERSION = "2024-08-01"  # 2023-06-01 confirmed live 2026-07-20 to 400 with
# NoRegisteredProviderFound for this subscription's centralindia-region servers -- bumped after
# live-testing against the real subscription surfaced the exact supported-version list.
STORAGE_ACCOUNTS_API_VERSION = "2023-01-01"
COGNITIVE_ACCOUNT_API_VERSION = "2023-05-01"
# Confirmed live 2026-07-20: the accounts/projects sub-resource (Azure AI Foundry Agents API) does not
# exist under Microsoft.CognitiveServices for api-version 2024-10-01 at all ("InvalidResourceType") --
# 2025-06-01 is the oldest non-preview version confirmed live to support it.
COGNITIVE_PROJECTS_API_VERSION = "2025-06-01"
WEB_API_VERSION = "2023-12-01"
LOG_ANALYTICS_API_VERSION = "2023-09-01"
METRICS_API_VERSION = "2019-07-01"
ACTIVITY_LOG_API_VERSION = "2015-04-01"
COMPUTE_API_VERSION = "2024-07-01"  # standalone VMs and VMSS/VMSS-instances alike -- confirmed live 2026-07-20
AKS_API_VERSION = "2024-09-01"
CONTAINERAPP_API_VERSION = "2024-03-01"

RT_REDIS = "Microsoft.Cache/redis"
RT_REDIS_ENTERPRISE = "Microsoft.Cache/redisEnterprise"
RT_POSTGRES_FLEXIBLE = "Microsoft.DBforPostgreSQL/flexibleServers"
RT_STORAGE_ACCOUNT = "Microsoft.Storage/storageAccounts"
RT_COGNITIVE_ACCOUNT = "Microsoft.CognitiveServices/accounts"
RT_SERVERFARM = "Microsoft.Web/serverfarms"
RT_SITE = "Microsoft.Web/sites"
RT_STATIC_SITE = "Microsoft.Web/staticSites"
RT_LOG_ANALYTICS_WORKSPACE = "Microsoft.OperationalInsights/workspaces"
RT_VM = "Microsoft.Compute/virtualMachines"
RT_VMSS = "Microsoft.Compute/virtualMachineScaleSets"
RT_VMSS_VM = "Microsoft.Compute/virtualMachineScaleSets/virtualMachines"
RT_AKS = "Microsoft.ContainerService/managedClusters"
RT_CONTAINERAPP = "Microsoft.App/containerApps"

_RG_RE = re.compile(r"/resourceGroups/([^/]+)/", re.IGNORECASE)


def _rg_from_id(resource_id: str) -> str:
    m = _RG_RE.search(resource_id)
    return m.group(1) if m else "(unknown)"


class ARMClient:
    def __init__(self, token_provider: Callable[[], str]):
        self._token = token_provider

    def get(self, path_or_url: str, api_version: Optional[str] = None, params: Optional[dict] = None) -> dict:
        import requests

        if path_or_url.startswith("http"):
            url = path_or_url
            p = dict(params or {})
            if api_version and "api-version=" not in url:
                p["api-version"] = api_version
        else:
            url = f"{ARM_BASE_URL}{path_or_url}"
            p = dict(params or {})
            p["api-version"] = api_version
        resp = requests.get(url, headers={"Authorization": f"Bearer {self._token()}"}, params=p, timeout=60)
        resp.raise_for_status()
        return resp.json()

    def list_paginated(self, path: str, api_version: str, params: Optional[dict] = None) -> list[dict]:
        items: list[dict] = []
        data = self.get(path, api_version, params)
        items.extend(data.get("value", []))
        next_link = data.get("nextLink")
        while next_link:
            data = self.get(next_link)
            items.extend(data.get("value", []))
            next_link = data.get("nextLink")
        return items

    def query_metrics(
        self,
        resource_id: str,
        metric_names: list[str],
        aggregation: str,
        timespan: str,
        filter_: Optional[str] = None,
        metric_namespace: Optional[str] = None,
        interval: str = "P1D",
    ) -> dict:
        # interval defaults to daily -- confirmed live 2026-07-20 that omitting it entirely makes Azure
        # Monitor default to a much finer granularity (looked like per-minute) for a full-month, two-
        # dimension-filtered query, which blew past the Metrics API's 8MB response cap (HTTP 400,
        # "response size ... exceeded maximum limit of 8MB") on a real Storage account's Transactions
        # metric. Daily bins are still summed/averaged correctly by this script either way.
        params = {"metricnames": ",".join(metric_names), "aggregation": aggregation, "timespan": timespan, "interval": interval}
        if filter_:
            params["$filter"] = filter_
        if metric_namespace:
            params["metricnamespace"] = metric_namespace
        return self.get(f"{resource_id}/providers/Microsoft.Insights/metrics", METRICS_API_VERSION, params)

    def activity_log_events(self, subscription_id: str, resource_id: str, start_iso: str, end_iso: str) -> list[dict]:
        filt = f"eventTimestamp ge '{start_iso}' and eventTimestamp le '{end_iso}' and resourceUri eq '{_odata_escape(resource_id)}'"
        data = self.get(
            f"/subscriptions/{subscription_id}/providers/microsoft.insights/eventtypes/management/values",
            ACTIVITY_LOG_API_VERSION,
            {"$filter": filt},
        )
        return data.get("value", [])


def list_resources_by_type(
    arm: ARMClient, subscription_id: str, resource_type: str, resource_groups: Optional[list[str]]
) -> list[dict]:
    """Subscription-wide by default (no need for the user to enumerate every
    resource group by hand); restricted to AZURE_RESOURCE_GROUP_FILTER /
    --resource-group if given, for faster iteration."""
    params = {"$filter": f"resourceType eq '{resource_type}'"}
    if resource_groups:
        items: list[dict] = []
        for rg in resource_groups:
            items.extend(
                arm.list_paginated(f"/subscriptions/{subscription_id}/resourceGroups/{rg}/resources", RESOURCES_LIST_API_VERSION, params)
            )
        return items
    return arm.list_paginated(f"/subscriptions/{subscription_id}/resources", RESOURCES_LIST_API_VERSION, params)


def _extract_metric_series(data: dict, metric_name: str) -> list[dict]:
    for m in data.get("value", []):
        if m.get("name", {}).get("value") == metric_name:
            ts = m.get("timeseries", [])
            if ts:
                return ts[0].get("data", [])
    return []


def _sum_of_series(points: list[dict], field_name: str) -> Optional[float]:
    vals = [p[field_name] for p in points if p.get(field_name) is not None]
    if not vals:
        return None
    return float(sum(vals))


def _average_of_series(points: list[dict], field_name: str = "average") -> Optional[float]:
    vals = [p[field_name] for p in points if p.get(field_name) is not None]
    if not vals:
        return None
    return float(sum(vals) / len(vals))


def _dimensioned_metric_totals(data: dict, metric_name: str, dimension_name: str, agg_field: str) -> dict[str, float]:
    """Sums/averages each distinct dimension value's timeseries separately
    -- e.g. BlobCapacity split by Tier, or Transactions split by ApiName."""
    result: dict[str, float] = {}
    for m in data.get("value", []):
        if m.get("name", {}).get("value") != metric_name:
            continue
        for ts in m.get("timeseries", []):
            dim_value = None
            for md in ts.get("metadatavalues", []) or []:
                if md.get("name", {}).get("value", "").lower() == dimension_name.lower():
                    dim_value = md.get("value")
            key = dim_value or "(none)"
            points = ts.get("data", [])
            vals = [p[agg_field] for p in points if p.get(agg_field) is not None]
            if not vals:
                continue
            value = sum(vals) if agg_field == "total" else (sum(vals) / len(vals))
            result[key] = result.get(key, 0.0) + value
    return result


# --------------------------------------------------------------------------
# Log Analytics Query API client -- a DIFFERENT token audience/scope than
# ARM (https://api.loganalytics.io/.default), hence its own token_provider,
# never shared with ARMClient's.
# --------------------------------------------------------------------------

class LogAnalyticsQueryClient:
    def __init__(self, token_provider: Callable[[], str]):
        self._token = token_provider

    def query(self, workspace_customer_id: str, kusto: str) -> dict:
        import requests

        resp = requests.post(
            f"https://api.loganalytics.io/v1/workspaces/{workspace_customer_id}/query",
            headers={"Authorization": f"Bearer {self._token()}"},
            json={"query": kusto},
            timeout=60,
        )
        resp.raise_for_status()
        return resp.json()


def _sum_kusto_column(result: dict, column_name: str) -> float:
    tables = result.get("tables", [])
    if not tables:
        return 0.0
    table = tables[0]
    cols = [c.get("name") for c in table.get("columns", [])]
    if column_name not in cols:
        return 0.0
    idx = cols.index(column_name)
    return sum(float(row[idx]) for row in table.get("rows", []) if row[idx] is not None)


# --------------------------------------------------------------------------
# Retail Prices API -- public, unauthenticated. Caches every distinct OData
# $filter string in-process so a run never re-queries the same meter twice.
# In --mock mode this makes ZERO network calls: `_mock_retail_lookup` below
# substring-matches the filter and returns a small canned response instead,
# so --mock exercises the exact same matching/picking logic as a live run
# without touching the network.
# --------------------------------------------------------------------------

class RetailPriceCache:
    BASE_URL = "https://prices.azure.com/api/retail/prices"

    def __init__(self, mock: bool = False):
        self._cache: dict[str, list[dict]] = {}
        self._mock = mock
        # Guards ONLY the dict read/write below -- build_live_report (2026-07-21 concurrency fix)
        # shares ONE RetailPriceCache across every worker thread, and nearly every calc_* function
        # calls .query() at least once. The lock is intentionally NOT held across the network call
        # itself: two threads racing on the exact same never-yet-cached $filter could each make the
        # same real Retail Prices request once (harmless -- same idempotent GET, same result, just
        # an occasional redundant call), but holding the lock across the request would serialize
        # every concurrent resource's pricing lookup behind one lock and defeat the point of the
        # concurrency fix this cache is now used under.
        self._lock = threading.Lock()

    def query(self, odata_filter: str) -> list[dict]:
        with self._lock:
            cached = self._cache.get(odata_filter)
        if cached is not None:
            return cached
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
        with self._lock:
            self._cache[odata_filter] = items
        return items


# ==========================================================================
# Category 1: Redis (Microsoft.Cache/redis, Microsoft.Cache/redisEnterprise)
# ==========================================================================

@dataclass
class RawRedisResource:
    resource_id: str
    name: str
    resource_group: str
    resource_type: str
    location: str
    sku_name: str  # classic: "Basic"/"Standard"/"Premium"; enterprise: e.g. "Enterprise_E10"
    sku_family: Optional[str] = None  # classic only: "C" or "P"
    sku_capacity: Optional[int] = None  # classic only
    created_at: Optional[datetime] = None


def fetch_redis_classic(arm: ARMClient, resource_id: str) -> RawRedisResource:
    data = arm.get(resource_id, REDIS_API_VERSION)
    sku = data.get("properties", {}).get("sku", {})
    created_at = _parse_arm_datetime(data.get("systemData", {}).get("createdAt"))
    return RawRedisResource(
        resource_id=resource_id,
        name=data.get("name", resource_id),
        resource_group=_rg_from_id(resource_id),
        resource_type=RT_REDIS,
        location=_normalize_region(data.get("location", "")),
        sku_name=sku.get("name", ""),
        sku_family=sku.get("family"),
        sku_capacity=sku.get("capacity"),
        created_at=created_at,
    )


def fetch_redis_enterprise(arm: ARMClient, resource_id: str) -> RawRedisResource:
    data = arm.get(resource_id, REDIS_ENTERPRISE_API_VERSION)
    sku = data.get("sku", {})  # top-level for redisEnterprise, not properties.sku
    created_at = _parse_arm_datetime(data.get("systemData", {}).get("createdAt"))
    return RawRedisResource(
        resource_id=resource_id,
        name=data.get("name", resource_id),
        resource_group=_rg_from_id(resource_id),
        resource_type=RT_REDIS_ENTERPRISE,
        location=_normalize_region(data.get("location", "")),
        sku_name=sku.get("name", ""),
        created_at=created_at,
    )


# family key (from sku.name's "{Family}_{Tier}", e.g. "Enterprise_E10") ->
# Retail Prices productName. Confirmed live against
# https://prices.azure.com/api/retail/prices on 2026-07-20.
_REDIS_ENTERPRISE_FAMILY_PRODUCT = {
    "enterprise": "Azure Redis Cache Enterprise",
    "enterpriseflash": "Azure Redis Cache Enterprise Flash",
    "balanced": "Azure Managed Redis - Balanced",
    "computeoptimized": "Azure Managed Redis - Compute Optimized",
    "memoryoptimized": "Azure Managed Redis - Memory Optimized",
    "flashoptimized": "Azure Managed Redis - Flash Optimized",
}


def _redis_hourly_rate(raw: RawRedisResource, retail: RetailPriceCache) -> tuple[Optional[float], str]:
    if raw.resource_type == RT_REDIS:
        if not (raw.sku_family and raw.sku_capacity is not None):
            return None, f"Missing sku.family/sku.capacity on {raw.name!r} -- can't build a Retail Prices filter."
        sku_code = f"{raw.sku_family}{raw.sku_capacity}"
        product = f"Azure Redis Cache {raw.sku_name}"
    else:
        family_key, _, tier_code = raw.sku_name.partition("_")
        product = _REDIS_ENTERPRISE_FAMILY_PRODUCT.get(family_key.lower())
        if not product or not tier_code:
            return None, (
                f"sku.name {raw.sku_name!r} doesn't parse as '<Family>_<TierCode>' against this PoC's known "
                f"Azure Managed Redis / Redis Enterprise family list."
            )
        sku_code = tier_code

    odata = (
        f"serviceName eq 'Redis Cache' and armRegionName eq '{raw.location}' and productName eq '{product}' "
        f"and skuName eq '{sku_code}' and type eq 'Consumption'"
    )
    items = retail.query(odata)
    # Prefer the base "<sku> Cache" meter over "<sku> Cache Instance" -- the
    # latter appears to price per-shard/instance for clustered configs, not
    # reconciled by this PoC (see note below if that's ever the only match).
    base = [i for i in items if i.get("meterName") == f"{sku_code} Cache"]
    if len(base) == 1:
        return float(base[0]["retailPrice"]), f"Matched meter {base[0]['meterName']!r} ({raw.location})."
    instance = [i for i in items if i.get("meterName") == f"{sku_code} Cache Instance"]
    if len(instance) == 1:
        return float(instance[0]["retailPrice"]), (
            f"Matched meter {instance[0]['meterName']!r} ({raw.location}) -- this is the 'Cache Instance' meter, "
            f"which may price per-shard/instance for clustered configs rather than the whole cache; not "
            f"reconciled against clustering config by this PoC."
        )
    return None, (
        f"{len(items)} Retail Prices meter(s) matched filter (product={product!r}, sku={sku_code!r}, "
        f"region={raw.location!r}) -- need exactly 1 of '<sku> Cache' or '<sku> Cache Instance'."
    )


def calc_redis_line(raw: RawRedisResource, retail: RetailPriceCache, period_start: datetime, period_end: datetime) -> UsageCostLine:
    hours = hours_of_overlap(period_start, period_end, raw.created_at)
    existence_confirmed = raw.created_at is not None
    rate, rate_note = _redis_hourly_rate(raw, retail)
    common = dict(resource_name=raw.name, resource_group=raw.resource_group, resource_type=raw.resource_type)
    if rate is None:
        return UsageCostLine(**common, category="Redis (time-based)", method="unavailable", amount_usd=None, note=rate_note)
    amount = hours * rate
    method = "computed" if existence_confirmed else "assumed"
    existence_note = (
        f"Existed since {raw.created_at.isoformat()} (systemData.createdAt)."
        if existence_confirmed
        else "No systemData.createdAt on this resource -- assumed it existed for the whole period, NOT independently confirmed."
    )
    return UsageCostLine(
        **common,
        category="Redis (time-based)",
        method=method,
        amount_usd=amount,
        note=f"{hours:.1f}h in period x ${rate:.4f}/hr ({raw.sku_name}, {raw.location}). {existence_note} {rate_note}",
    )


# ==========================================================================
# Category 2: PostgreSQL Flexible Server
# ==========================================================================

@dataclass
class RawPostgresServer:
    resource_id: str
    name: str
    resource_group: str
    location: str
    sku_name: str
    created_at: Optional[datetime] = None
    storage_avg_bytes: Optional[float] = None  # None => storage_used metric query failed/returned nothing
    activity_log_events: Optional[list[dict]] = None  # None => Activity Log query failed


def _is_postgres_stop_start(event: dict) -> bool:
    op = event.get("operationName", {})
    op_value = (op.get("value") if isinstance(op, dict) else op) or ""
    return op_value.endswith("/flexibleServers/stop/action") or op_value.endswith("/flexibleServers/start/action")


def fetch_postgres_server(arm: ARMClient, subscription_id: str, resource_id: str, period_start: datetime, period_end: datetime) -> RawPostgresServer:
    data = arm.get(resource_id, POSTGRES_FLEXIBLE_API_VERSION)
    sku = data.get("sku", {})
    created_at = _parse_arm_datetime(data.get("systemData", {}).get("createdAt"))

    storage_avg_bytes: Optional[float] = None
    try:
        timespan = f"{_iso(period_start)}/{_iso(period_end)}"
        metrics = arm.query_metrics(resource_id, ["storage_used"], "Average", timespan)
        storage_avg_bytes = _average_of_series(_extract_metric_series(metrics, "storage_used"), "average")
    except Exception:
        storage_avg_bytes = None

    activity_log_events: Optional[list[dict]] = None
    try:
        events = arm.activity_log_events(subscription_id, resource_id, _iso(period_start), _iso(period_end))
        activity_log_events = [e for e in events if _is_postgres_stop_start(e)]
    except Exception:
        activity_log_events = None

    return RawPostgresServer(
        resource_id=resource_id,
        name=data.get("name", resource_id),
        resource_group=_rg_from_id(resource_id),
        location=_normalize_region(data.get("location", "")),
        sku_name=sku.get("name", ""),
        created_at=created_at,
        storage_avg_bytes=storage_avg_bytes,
        activity_log_events=activity_log_events,
    )


_SKU_NAME_RE = re.compile(r"^Standard_([A-Za-z]+?)(\d+)([a-z]*)(?:_v(\d+))?$")

# Parsed SKU series key (e.g. "Ddsv4", "B", "Eadsv5") -> Retail Prices
# productName. Confirmed live against the Retail Prices API on 2026-07-20;
# series not in this map (Confidential Compute, Mdsv2, HorizonDB, ...) are
# rare for a plain app database and deliberately left unmapped -- they
# render as UNAVAILABLE with the parsed key shown, rather than guessed at.
_POSTGRES_SERIES_PRODUCT = {
    "Dsv3": "General Purpose Dsv3 Series Compute",
    "Ddsv4": "General Purpose Ddsv4 Series Compute",
    "Ddsv5": "General Purpose Ddsv5 Series Compute",
    "Ddsv6": "General Purpose Ddsv6 Series Compute",
    "Dadsv5": "General Purpose Dadsv5 Series Compute",
    "Dasv6": "General Purpose Dasv6 Series Compute",
    "Dsv6": "General Purpose Dsv6 Series Compute",
    "Esv3": "Memory Optimized Esv3 Series Compute",
    "Edsv4": "Memory Optimized Edsv4 Series Compute",
    "Edsv5": "Memory Optimized Edsv5 Series Compute",
    "Edsv6": "Memory Optimized Edsv6 Series Compute",
    "Eadsv5": "Memory Optimized Eadsv5 Series Compute",
    "Eadsv6": "Memory Optimized Eadsv6 Series Compute",
    "Easv6": "Memory Optimized Easv6 Series Compute",
}


def _parse_postgres_sku(sku_name: str) -> Optional[tuple[str, int, str, Optional[int]]]:
    """'Standard_D4ds_v4' -> ('D', 4, 'ds', 4); 'Standard_B1ms' -> ('B', 1, 'ms', None)."""
    m = _SKU_NAME_RE.match(sku_name)
    if not m:
        return None
    family, vcores, modifiers, version = m.groups()
    return family.upper(), int(vcores), modifiers.lower(), (int(version) if version else None)


def _postgres_compute_hourly_rate(sku_name: str, region: str, retail: RetailPriceCache) -> tuple[Optional[float], str, bool]:
    """Returns (rate, note, is_approximate). is_approximate is True only for
    the generic-per-vCore fallback path below, where no published rate exists
    for the exact vCore size and this PoC substitutes a per-vCore rate x vCore
    count instead -- a real, measured quantity priced through a model with a
    known, disclosed imprecision (per this module's APPROXIMATE definition),
    not an exact meter match."""
    parsed = _parse_postgres_sku(sku_name)
    if not parsed:
        return None, f"Could not parse PostgreSQL sku.name {sku_name!r} against the known VM-series naming pattern.", False
    family, vcores, modifiers, version = parsed

    if family == "B":
        vm_name = sku_name.replace("Standard_", "")
        product = "Azure Database for PostgreSQL Flexible Server Burstable BS Series Compute"
        odata = (
            f"serviceName eq 'Azure Database for PostgreSQL' and armRegionName eq '{region}' "
            f"and productName eq '{product}' and type eq 'Consumption'"
        )
        items = retail.query(odata)
        matches = [i for i in items if i.get("skuName", "").lower() == vm_name.lower()]
        if len(matches) == 1:
            return float(matches[0]["retailPrice"]), f"Matched meter {matches[0]['meterName']!r} ({region}).", False
        return None, f"{len(matches)} Retail Prices meter(s) matched Burstable SKU {vm_name!r} in {region} (need exactly 1).", False

    key = f"{family}{modifiers}v{version}" if version else f"{family}{modifiers}"
    product_suffix = _POSTGRES_SERIES_PRODUCT.get(key)
    if not product_suffix:
        return None, f"SKU series {key!r} (parsed from {sku_name!r}) isn't in this PoC's known Retail Prices series mapping.", False
    product = f"Azure Database for PostgreSQL Flexible Server {product_suffix}"
    odata = (
        f"serviceName eq 'Azure Database for PostgreSQL' and armRegionName eq '{region}' "
        f"and productName eq '{product}' and type eq 'Consumption'"
    )
    items = retail.query(odata)
    exact = [i for i in items if i.get("skuName", "").lower() == f"{vcores} vcore"]
    if len(exact) == 1:
        return float(exact[0]["retailPrice"]), f"Matched marketed size {exact[0]['skuName']!r} directly ({exact[0]['meterName']!r}, {region}).", False
    generic = [i for i in items if i.get("skuName", "").lower() == "vcore"]
    if len(generic) == 1:
        per_vcore = float(generic[0]["retailPrice"])
        return per_vcore * vcores, (
            f"No published rate for the exact {vcores}-vCore size in {product!r} -- used the generic per-vCore "
            f"rate (${per_vcore:.4f}/vCore-hr) x {vcores}."
        ), True
    return None, (
        f"Found {len(items)} Retail Prices row(s) for {product!r} in {region} but none matched {vcores} vCore(s) "
        f"exactly or a generic per-vCore rate (need exactly 1 of either)."
    ), False


def _postgres_storage_gb_month_rate(region: str, retail: RetailPriceCache) -> tuple[Optional[float], str]:
    odata = (
        f"serviceName eq 'Azure Database for PostgreSQL' and armRegionName eq '{region}' "
        f"and productName eq 'Az DB for PostgreSQL Flexible Server Storage' and type eq 'Consumption'"
    )
    items = retail.query(odata)
    matches = [i for i in items if i.get("meterName") == "Storage Data Stored"]
    if len(matches) == 1:
        return float(matches[0]["retailPrice"]), f"Matched meter {matches[0]['meterName']!r} ({region})."
    return None, f"{len(matches)} Retail Prices meter(s) matched PostgreSQL storage in {region} (need exactly 1)."


def calc_postgres_lines(raw: RawPostgresServer, retail: RetailPriceCache, period_start: datetime, period_end: datetime) -> list[UsageCostLine]:
    common = dict(resource_name=raw.name, resource_group=raw.resource_group, resource_type=RT_POSTGRES_FLEXIBLE)
    lines: list[UsageCostLine] = []

    # --- storage ---
    days_in_period = (period_end - period_start).total_seconds() / 86400.0
    if raw.storage_avg_bytes is None:
        lines.append(
            UsageCostLine(**common, category="PostgreSQL Flexible Server -- storage", method="unavailable", amount_usd=None,
                          note="storage_used Monitor metric query failed or returned zero data points.")
        )
    else:
        avg_gb = raw.storage_avg_bytes / (1024 ** 3)
        rate, rate_note = _postgres_storage_gb_month_rate(raw.location, retail)
        if rate is None:
            lines.append(UsageCostLine(**common, category="PostgreSQL Flexible Server -- storage", method="unavailable", amount_usd=None, note=rate_note))
        else:
            prorated_rate = rate * (days_in_period / 30.0)
            amount = avg_gb * prorated_rate
            lines.append(
                UsageCostLine(
                    **common, category="PostgreSQL Flexible Server -- storage", method="computed", amount_usd=amount,
                    note=f"avg {avg_gb:,.2f} GB x ${prorated_rate:.5f}/GB (prorated {days_in_period:.1f}/30 days of "
                    f"${rate:.5f}/GB-month, real storage_used Monitor metric). {rate_note}",
                )
            )

    # --- compute hours ---
    total_hours = (period_end - period_start).total_seconds() / 3600.0
    if raw.activity_log_events is None:
        hours = total_hours
        method = "assumed"
        existence_note = (
            "Activity Log query failed or is past its 90-day retention window for this period -- assumed "
            "always-on for the whole period, NOT independently confirmed."
        )
    elif not raw.activity_log_events:
        hours = total_hours
        method = "assumed"
        existence_note = (
            "Activity Log query succeeded and returned zero stop/start events -- assumed always-on for the "
            "whole period (no evidence of downtime, but not positively confirmed by an uptime signal either)."
        )
    else:
        hours = reconcile_running_hours_from_activity_log(raw.activity_log_events, period_start, period_end)
        method = "computed"
        existence_note = f"Reconciled from {len(raw.activity_log_events)} stop/start Activity Log event(s) in this period."

    rate, rate_note, rate_is_approximate = _postgres_compute_hourly_rate(raw.sku_name, raw.location, retail)
    if rate is None:
        lines.append(
            UsageCostLine(**common, category="PostgreSQL Flexible Server -- compute", method="unavailable", amount_usd=None,
                          note=f"{existence_note} {rate_note}")
        )
    else:
        amount = hours * rate
        # The generic-per-vCore fallback rate is a real, measured quantity priced through a model with a
        # known, disclosed imprecision (no published rate for the exact vCore size), so it's APPROXIMATE
        # regardless of how confidently the running-hours quantity itself was established above.
        line_method = "approximate" if rate_is_approximate else method
        note_prefix = "APPROXIMATE: " if rate_is_approximate else ""
        lines.append(
            UsageCostLine(
                **common, category="PostgreSQL Flexible Server -- compute", method=line_method, amount_usd=amount,
                note=f"{note_prefix}{hours:.1f}h x ${rate:.4f}/hr ({raw.sku_name}). {existence_note} {rate_note}",
            )
        )
    return lines


# ==========================================================================
# Category 3: Storage accounts (Blob)
# ==========================================================================

@dataclass
class RawStorageAccount:
    resource_id: str
    name: str
    resource_group: str
    location: str
    sku_name: str  # e.g. "Standard_LRS"
    access_tier: Optional[str] = None  # ARM properties.accessTier, e.g. "Hot"/"Cool" -- None if not exposed (e.g. Premium)
    capacity_by_tier: Optional[dict[str, float]] = None  # tier -> avg bytes; None => BlobCapacity query failed
    transactions_by_kind: Optional[dict[str, float]] = None  # "read"/"write" -> count; None => Transactions query failed


_WRITE_API_PREFIXES = ("put", "delete", "setblob", "appendblock", "copyblob", "lease")
_READ_API_PREFIXES = ("get", "list", "head")


def _bucket_api_name(api_name: str) -> Optional[str]:
    a = (api_name or "").lower()
    if a.startswith(_READ_API_PREFIXES):
        return "read"
    if a.startswith(_WRITE_API_PREFIXES):
        return "write"
    return None  # neither bucket confidently -- excluded, not silently misclassified


def fetch_storage_account(arm: ARMClient, resource_id: str, period_start: datetime, period_end: datetime) -> RawStorageAccount:
    data = arm.get(resource_id, STORAGE_ACCOUNTS_API_VERSION)
    sku = data.get("sku", {})
    access_tier = data.get("properties", {}).get("accessTier")
    blob_id = f"{resource_id}/blobServices/default"
    timespan = f"{_iso(period_start)}/{_iso(period_end)}"

    capacity_by_tier: Optional[dict[str, float]] = None
    try:
        # BlobCapacity's max supported time grain is 1 hour, NOT 1 day -- confirmed live 2026-07-20
        # (P1D fails with "Commonly allowed time grains: 01:00:00 ... can not support requested time
        # grain: 1.00:00:00"), unlike Transactions/storage_used which do accept a full day. Averaging
        # 720 hourly points client-side is equivalent to what a single P1D point would have given anyway.
        m = arm.query_metrics(blob_id, ["BlobCapacity"], "Average", timespan, filter_="Tier eq '*'", interval="PT1H")
        capacity_by_tier = _dimensioned_metric_totals(m, "BlobCapacity", "Tier", "average")
    except Exception:
        capacity_by_tier = None

    transactions_by_kind: Optional[dict[str, float]] = None
    try:
        m = arm.query_metrics(blob_id, ["Transactions"], "Total", timespan, filter_="ResponseType eq 'Success' and ApiName eq '*'")
        by_api = _dimensioned_metric_totals(m, "Transactions", "ApiName", "total")
        transactions_by_kind = {"read": 0.0, "write": 0.0}
        for api_name, count in by_api.items():
            bucket = _bucket_api_name(api_name)
            if bucket:
                transactions_by_kind[bucket] += count
    except Exception:
        transactions_by_kind = None

    return RawStorageAccount(
        resource_id=resource_id,
        name=data.get("name", resource_id),
        resource_group=_rg_from_id(resource_id),
        location=_normalize_region(data.get("location", "")),
        sku_name=sku.get("name", ""),
        access_tier=access_tier,
        capacity_by_tier=capacity_by_tier,
        transactions_by_kind=transactions_by_kind,
    )


def _blob_redundancy(sku_name: str) -> str:
    return sku_name.split("_")[-1] if "_" in sku_name else "LRS"


def _blob_storage_gb_month_rate(tier: str, sku_name: str, region: str, retail: RetailPriceCache) -> tuple[Optional[float], str]:
    redundancy = _blob_redundancy(sku_name)
    sku_search = f"{tier} {redundancy}"
    odata = (
        f"serviceName eq 'Storage' and armRegionName eq '{region}' and productName eq 'General Block Blob v2' "
        f"and skuName eq '{sku_search}' and type eq 'Consumption'"
    )
    items = retail.query(odata)
    matches = [i for i in items if "Data Stored" in i.get("meterName", "") and i.get("tierMinimumUnits", 0) == 0]
    if len(matches) == 1:
        return float(matches[0]["retailPrice"]), (
            f"Matched meter {matches[0]['meterName']!r} ({region}), first-volume-tier rate only -- tiered "
            f"volume discounts not modeled."
        )
    return None, f"{len(matches)} Retail Prices meter(s) matched {sku_search!r} Data Stored in {region} (need exactly 1)."


def _blob_transaction_rate(kind: str, access_tier: str, sku_name: str, region: str, retail: RetailPriceCache) -> tuple[Optional[float], str]:
    redundancy = _blob_redundancy(sku_name)
    sku_search = f"{access_tier} {redundancy}"
    odata = (
        f"serviceName eq 'Storage' and armRegionName eq '{region}' and productName eq 'General Block Blob v2' "
        f"and skuName eq '{sku_search}' and type eq 'Consumption'"
    )
    items = retail.query(odata)
    op_token = "Write Operations" if kind == "write" else "Read Operations"
    matches = [i for i in items if op_token in i.get("meterName", "")]
    if len(matches) == 1:
        return float(matches[0]["retailPrice"]), f"Matched meter {matches[0]['meterName']!r} ({region})."
    return None, f"{len(matches)} Retail Prices meter(s) matched {kind} operations for {sku_search!r} in {region} (need exactly 1)."


def calc_storage_account_lines(raw: RawStorageAccount, retail: RetailPriceCache, period_start: datetime, period_end: datetime) -> list[UsageCostLine]:
    common = dict(resource_name=raw.name, resource_group=raw.resource_group, resource_type=RT_STORAGE_ACCOUNT)
    lines: list[UsageCostLine] = []
    days_in_period = (period_end - period_start).total_seconds() / 86400.0

    if raw.capacity_by_tier is None:
        lines.append(
            UsageCostLine(**common, category="Storage account -- Blob capacity", method="unavailable", amount_usd=None,
                          note="BlobCapacity Monitor metric query failed.")
        )
    elif not raw.capacity_by_tier:
        lines.append(
            UsageCostLine(**common, category="Storage account -- Blob capacity", method="computed", amount_usd=0.0,
                          note="BlobCapacity metric returned zero data points for every tier this period -- measured zero, not an error.")
        )
    else:
        for tier, avg_bytes in raw.capacity_by_tier.items():
            avg_gb = avg_bytes / (1024 ** 3)
            if tier == "Untiered":
                # Confirmed live 2026-07-20: legacy general-purpose v1 ("kind": "Storage") accounts
                # report BlobCapacity under a synthetic "Untiered" dimension value instead of Hot/Cool/
                # Archive -- this PoC's "General Block Blob v2" pricing model (Hot/Cool/Archive tiering)
                # doesn't apply to them at all, so this is reported as its own specific gap rather than
                # a generic "no rate found for tier 'Untiered'" that would look like a lookup bug.
                lines.append(
                    UsageCostLine(
                        **common, category="Storage account -- Blob capacity (Untiered)", method="unavailable", amount_usd=None,
                        note=f"avg {avg_gb:,.2f} GB measured, but this is a legacy general-purpose v1 storage account "
                        f"(kind != StorageV2/BlobStorage) with no Hot/Cool/Archive access-tier concept -- this PoC's "
                        f"Blob v2 tiered pricing model doesn't have a rate to apply to it.",
                    )
                )
                continue
            rate, rate_note = _blob_storage_gb_month_rate(tier, raw.sku_name, raw.location, retail)
            if rate is None:
                lines.append(UsageCostLine(**common, category=f"Storage account -- Blob capacity ({tier})", method="unavailable", amount_usd=None, note=rate_note))
                continue
            prorated_rate = rate * (days_in_period / 30.0)
            amount = avg_gb * prorated_rate
            lines.append(
                UsageCostLine(
                    **common, category=f"Storage account -- Blob capacity ({tier})", method="computed", amount_usd=amount,
                    note=f"avg {avg_gb:,.2f} GB x ${prorated_rate:.5f}/GB (prorated {days_in_period:.1f}/30 days of "
                    f"${rate:.5f}/GB-month). {rate_note}",
                )
            )

    if raw.transactions_by_kind is None:
        lines.append(
            UsageCostLine(**common, category="Storage account -- transactions", method="unavailable", amount_usd=None,
                          note="Transactions Monitor metric query failed.")
        )
    else:
        access_tier = raw.access_tier or "Hot"
        tier_was_confirmed = raw.access_tier is not None
        for kind in ("read", "write"):
            count = raw.transactions_by_kind.get(kind, 0.0)
            rate, rate_note = _blob_transaction_rate(kind, access_tier, raw.sku_name, raw.location, retail)
            label = f"Storage account -- {kind} transactions"
            if rate is None:
                lines.append(UsageCostLine(**common, category=label, method="unavailable", amount_usd=None, note=rate_note))
                continue
            amount = (count / 10_000.0) * rate
            zero_note = " Measured zero operations this period." if count == 0 else ""
            tier_note = (
                f"Account's own accessTier ({access_tier})." if tier_was_confirmed
                else f"properties.accessTier not exposed on this account -- ASSUMED {access_tier} for pricing purposes."
            )
            lines.append(
                UsageCostLine(
                    **common, category=label, method="approximate", amount_usd=amount,
                    note=f"APPROXIMATE: {count:,.0f} successful {kind} op(s) x ${rate:.4f}/10K, priced at {tier_note} "
                    f"The Transactions metric doesn't reveal per-blob tier overrides, so this assumes every "
                    f"operation is priced at the account's default tier.{zero_note} {rate_note}",
                )
            )
    return lines


# ==========================================================================
# Category 4: Azure OpenAI / Azure AI Foundry
# ==========================================================================

@dataclass
class RawOpenAIAccount:
    resource_id: str
    name: str
    resource_group: str
    location: str
    tokens_by_deployment: Optional[dict[str, tuple[float, float]]] = None  # deployment -> (input_tokens, output_tokens)
    # Agents API fix (2026-07-20): a Foundry account can ALSO have usage under a .../accounts/{account}/
    # projects/{project} sub-resource, queried with AgentInputTokens/AgentOutputTokens (dimensioned by
    # ModelName, NOT ModelDeploymentName -- confirmed live: requesting the ModelDeploymentName dimension on
    # these two metrics 400s with "does not support requested dimension combination"). None => the /projects
    # listing itself failed or isn't supported on this account (kind != AIServices, or API version too old);
    # {} => listing succeeded but zero projects exist; project_name -> None => that project's own metric query
    # failed; project_name -> {} => that project's metrics were queried successfully and returned genuine zero
    # usage for every model.
    agent_tokens_by_project: Optional[dict[str, Optional[dict[str, tuple[float, float]]]]] = None


def fetch_openai_account(arm: ARMClient, resource_id: str, period_start: datetime, period_end: datetime) -> RawOpenAIAccount:
    data = arm.get(resource_id, COGNITIVE_ACCOUNT_API_VERSION)
    timespan = f"{_iso(period_start)}/{_iso(period_end)}"
    tokens_by_deployment: Optional[dict[str, tuple[float, float]]] = None
    try:
        prompt = arm.query_metrics(resource_id, ["ProcessedPromptTokens"], "Total", timespan, filter_="ModelDeploymentName eq '*'")
        gen = arm.query_metrics(resource_id, ["GeneratedTokens"], "Total", timespan, filter_="ModelDeploymentName eq '*'")
        prompt_by_dep = _dimensioned_metric_totals(prompt, "ProcessedPromptTokens", "ModelDeploymentName", "total")
        gen_by_dep = _dimensioned_metric_totals(gen, "GeneratedTokens", "ModelDeploymentName", "total")
        deployments = set(prompt_by_dep) | set(gen_by_dep)
        tokens_by_deployment = {dep: (prompt_by_dep.get(dep, 0.0), gen_by_dep.get(dep, 0.0)) for dep in deployments}
    except Exception:
        tokens_by_deployment = None

    agent_tokens_by_project: Optional[dict[str, Optional[dict[str, tuple[float, float]]]]] = None
    try:
        projects = arm.list_paginated(f"{resource_id}/projects", COGNITIVE_PROJECTS_API_VERSION)
        agent_tokens_by_project = {}
        for p in projects:
            # p['name'] is e.g. 'sonic-agent/Sonic Agent' (parent/child) -- confirmed live 2026-07-20 the
            # project's own path segment can contain a space ('Sonic Agent'); use p['id'] (the full ARM
            # resource ID) directly rather than reconstructing the path, so this never has to worry about
            # URL-encoding that space itself (requests' params handling does it correctly either way).
            project_resource_id = p.get("id") or resource_id
            project_name = (p.get("name") or "").split("/")[-1] or project_resource_id
            try:
                in_m = arm.query_metrics(project_resource_id, ["AgentInputTokens"], "Total", timespan, filter_="ModelName eq '*'")
                out_m = arm.query_metrics(project_resource_id, ["AgentOutputTokens"], "Total", timespan, filter_="ModelName eq '*'")
                in_by_model = _dimensioned_metric_totals(in_m, "AgentInputTokens", "ModelName", "total")
                out_by_model = _dimensioned_metric_totals(out_m, "AgentOutputTokens", "ModelName", "total")
                models = set(in_by_model) | set(out_by_model)
                agent_tokens_by_project[project_name] = {mo: (in_by_model.get(mo, 0.0), out_by_model.get(mo, 0.0)) for mo in models}
            except Exception:
                agent_tokens_by_project[project_name] = None
    except Exception:
        agent_tokens_by_project = None
    return RawOpenAIAccount(
        resource_id=resource_id,
        name=data.get("name", resource_id),
        resource_group=_rg_from_id(resource_id),
        location=_normalize_region(data.get("location", "")),
        tokens_by_deployment=tokens_by_deployment,
        agent_tokens_by_project=agent_tokens_by_project,
    )


_AOAI_TOKEN_MATCH_EXCLUDE = {"batch", "pp", "cd", "dz"}


def _aoai_product_for_model(model: str) -> Optional[str]:
    m = model.lower().replace("_", "-")
    if m.startswith(("gpt-5", "gpt5")):
        return "Azure OpenAI GPT5"
    if m.startswith(("gpt-4o", "gpt-4", "gpt4")):
        return "Azure OpenAI"
    if m.startswith(("o1", "o3", "o4")):
        return "Azure OpenAI Reasoning"
    if "embedding" in m:
        return "Azure OpenAI Embedding"
    return None


def _tokenize(s: str) -> set[str]:
    return set(re.split(r"[^a-z0-9]+", s.lower())) - {""}


def _aoai_token_rate(model: str, region: str, direction: str, retail: RetailPriceCache) -> tuple[Optional[float], str]:
    product = _aoai_product_for_model(model)
    if not product:
        return None, f"Model {model!r} isn't in this PoC's known Azure OpenAI product mapping."
    odata = f"productName eq '{product}' and armRegionName eq '{region}' and type eq 'Consumption'"
    items = retail.query(odata)
    required = _tokenize(model) - {"gpt"}
    required.add("gl")  # "Global" deployment-type tier, per this ticket's pricing request
    dir_tokens = {"inp"} if direction == "input" else {"opt", "outpt", "out"}
    matches = []
    for i in items:
        mt = _tokenize(i.get("meterName", ""))
        if required <= mt and (mt & dir_tokens) and not (mt & _AOAI_TOKEN_MATCH_EXCLUDE):
            matches.append(i)
    if len(matches) == 1:
        return float(matches[0]["retailPrice"]), f"Matched meter {matches[0]['meterName']!r} ({region})."
    return None, (
        f"{len(matches)} Retail Prices meter(s) unambiguously matched model {model!r} ({direction}) in {region} "
        f"under {product!r} (need exactly 1, out of {len(items)} candidate rows) -- Azure OpenAI's retail meter "
        f"naming is dense/non-standard across model versions; refusing to guess."
    )


def calc_openai_lines(raw: RawOpenAIAccount, retail: RetailPriceCache, period_start: datetime, period_end: datetime) -> list[UsageCostLine]:
    common = dict(resource_name=raw.name, resource_group=raw.resource_group, resource_type=RT_COGNITIVE_ACCOUNT)
    lines: list[UsageCostLine] = []

    # --- classic (non-Agents) deployment-level usage -- unchanged from before the 2026-07-20 Agents fix ---
    classic_checked = raw.tokens_by_deployment is not None
    classic_has_usage = bool(raw.tokens_by_deployment)
    if classic_has_usage:
        for deployment, (input_tokens, output_tokens) in raw.tokens_by_deployment.items():
            in_rate, in_note = _aoai_token_rate(deployment, raw.location, "input", retail)
            out_rate, out_note = _aoai_token_rate(deployment, raw.location, "output", retail)
            if in_rate is None or out_rate is None:
                lines.append(
                    UsageCostLine(**common, category=f"Azure OpenAI -- {deployment}", method="unavailable", amount_usd=None,
                                  note=f"input: {in_note} | output: {out_note}")
                )
                continue
            amount = (input_tokens / 1_000_000.0) * in_rate + (output_tokens / 1_000_000.0) * out_rate
            lines.append(
                UsageCostLine(
                    **common, category=f"Azure OpenAI -- {deployment}", method="computed", amount_usd=amount,
                    note=f"{input_tokens:,.0f} input tok x ${in_rate:.4f}/1M + {output_tokens:,.0f} output tok x "
                    f"${out_rate:.4f}/1M. {in_note} {out_note}",
                )
            )

    # --- Agents API fix (2026-07-20): query the .../accounts/{account}/projects/{project} sub-resource(s)
    # TOO, in addition to the classic path above -- an account can plausibly have both kinds of usage. ---
    agents_checked = raw.agent_tokens_by_project is not None
    any_agent_usage = False
    if agents_checked:
        for project_name, models in raw.agent_tokens_by_project.items():
            if models is None:
                lines.append(
                    UsageCostLine(**common, category=f"Azure OpenAI -- Agents ({project_name})", method="unavailable", amount_usd=None,
                                  note=f"AgentInputTokens/AgentOutputTokens Monitor metric query failed for project {project_name!r}.")
                )
                continue
            if not models:
                continue  # this project's metrics were queried successfully and are genuinely zero -- folded into the combined line below
            any_agent_usage = True
            for model, (input_tokens, output_tokens) in models.items():
                in_rate, in_note = _aoai_token_rate(model, raw.location, "input", retail)
                out_rate, out_note = _aoai_token_rate(model, raw.location, "output", retail)
                if in_rate is None or out_rate is None:
                    lines.append(
                        UsageCostLine(**common, category=f"Azure OpenAI -- Agents ({project_name}/{model})", method="unavailable", amount_usd=None,
                                      note=f"input: {in_note} | output: {out_note}")
                    )
                    continue
                amount = (input_tokens / 1_000_000.0) * in_rate + (output_tokens / 1_000_000.0) * out_rate
                lines.append(
                    UsageCostLine(
                        **common, category=f"Azure OpenAI -- Agents ({project_name}/{model})", method="computed", amount_usd=amount,
                        note=f"{input_tokens:,.0f} input tok x ${in_rate:.4f}/1M + {output_tokens:,.0f} output tok x "
                        f"${out_rate:.4f}/1M (Agents API, project {project_name!r}). {in_note} {out_note}",
                    )
                )

    if not classic_has_usage and not any_agent_usage:
        # Neither path produced billable usage -- distinguish "we checked both and found real zero" from
        # "we couldn't check" per this file's core honesty principle (never a silent/ambiguous $0).
        if classic_checked and agents_checked:
            project_names = list(raw.agent_tokens_by_project.keys())
            lines.append(UsageCostLine(
                **common, category="Azure OpenAI -- tokens", method="computed", amount_usd=0.0,
                note="Checked BOTH the classic ProcessedPromptTokens/GeneratedTokens metrics (account-level) AND "
                f"the Agents API's AgentInputTokens/AgentOutputTokens metrics (every .../projects/{{project}} "
                f"sub-resource found: {project_names or '(none)'}) -- both genuinely returned zero data for every "
                "model this period. This is a real, measured zero, not an unchecked gap.",
            ))
        elif not classic_checked and not agents_checked:
            lines.append(UsageCostLine(
                **common, category="Azure OpenAI -- tokens", method="unavailable", amount_usd=None,
                note="Both the classic ProcessedPromptTokens/GeneratedTokens metric query AND the Agents API "
                "project-listing/metric query failed -- could not check either path.",
            ))
        elif not classic_checked:
            project_names = list(raw.agent_tokens_by_project.keys())
            lines.append(UsageCostLine(
                **common, category="Azure OpenAI -- tokens", method="unavailable", amount_usd=None,
                note="Classic ProcessedPromptTokens/GeneratedTokens metric query failed. The Agents API path WAS "
                f"checked and returned zero usage for every project/model found ({project_names or 'no projects found'}), "
                "so this account's true total may still be understated if the classic path had real usage.",
            ))
        else:  # agents path could not be checked at all
            lines.append(UsageCostLine(
                **common, category="Azure OpenAI -- tokens", method="unavailable", amount_usd=None,
                note="Classic ProcessedPromptTokens/GeneratedTokens metrics returned zero usage (confirmed), but "
                "this PoC could not list/query the Agents API's .../projects sub-resource on this account (query "
                "failed, or unsupported on this account kind/API version) -- cannot rule out Agents-API usage. "
                "KNOWN GAP, not guessed at.",
            ))
    return lines


# ==========================================================================
# Category 5: App Service Plans (serverFarms)
# ==========================================================================

@dataclass
class RawAppServicePlan:
    resource_id: str
    name: str
    resource_group: str
    location: str
    sku_name: str
    sku_tier: str
    capacity: int
    is_linux: bool
    created_at: Optional[datetime] = None


def fetch_app_service_plan(arm: ARMClient, resource_id: str) -> RawAppServicePlan:
    data = arm.get(resource_id, WEB_API_VERSION)
    sku = data.get("sku", {})
    props = data.get("properties", {})
    created_at = _parse_arm_datetime(data.get("systemData", {}).get("createdAt"))
    return RawAppServicePlan(
        resource_id=resource_id,
        name=data.get("name", resource_id),
        resource_group=_rg_from_id(resource_id),
        location=_normalize_region(data.get("location", "")),
        sku_name=sku.get("name", ""),
        sku_tier=sku.get("tier", ""),
        capacity=sku.get("capacity") or 1,
        is_linux=bool(props.get("reserved")),
        created_at=created_at,
    )


_ASP_TIER_PRODUCT = {
    "free": "Azure App Service Free Plan",
    "shared": "Azure App Service Shared Plan",
    "basic": "Azure App Service Basic Plan",
    "standard": "Azure App Service Standard Plan",
    "premiumv2": "Azure App Service Premium v2 Plan",
    "premiumv3": "Azure App Service Premium v3 Plan",
    "premiumv4": "Azure App Service Premium v4 Plan",
    "isolated": "Azure App Service Isolated Plan",
    "isolatedv2": "Azure App Service Isolated v2 Plan",
    "isolatedv4": "Azure App Service Isolated v4 Plan",
}


def _asp_hourly_rate(tier: str, sku_name: str, region: str, is_linux: bool, retail: RetailPriceCache) -> tuple[Optional[float], str]:
    key = tier.lower().replace(" ", "")
    product = _ASP_TIER_PRODUCT.get(key)
    if not product:
        return None, f"Tier {tier!r} isn't in this PoC's known App Service tier->product mapping."
    if is_linux and product != "Azure App Service Free Plan":
        product = f"{product} - Linux"
    odata = f"serviceName eq 'Azure App Service' and armRegionName eq '{region}' and productName eq '{product}' and type eq 'Consumption'"
    items = retail.query(odata)
    # ARM's sku.name has no space ("P1v3"); Retail Prices' skuName often does
    # ("P1 v3") -- normalize both sides before comparing.
    norm_target = sku_name.replace(" ", "").lower()
    matches = [i for i in items if i.get("skuName", "").replace(" ", "").lower() == norm_target]
    if len(matches) == 1:
        return float(matches[0]["retailPrice"]), f"Matched meter {matches[0]['meterName']!r} ({region})."
    return None, f"{len(matches)} Retail Prices meter(s) matched sku {sku_name!r} under {product!r} in {region} (need exactly 1)."


def calc_app_service_plan_line(raw: RawAppServicePlan, retail: RetailPriceCache, period_start: datetime, period_end: datetime) -> UsageCostLine:
    common = dict(resource_name=raw.name, resource_group=raw.resource_group, resource_type=RT_SERVERFARM)
    if raw.sku_tier.lower() in ("dynamic", "flexconsumption"):
        # Confirmed live 2026-07-20: a Y1/Consumption (or Flex Consumption) Function App plan's
        # sku.tier is "Dynamic"/"FlexConsumption", not one of the hourly-billed tiers below -- these
        # plans have NO per-hour serverFarm charge at all. Their entire cost is metered via the linked
        # Function App's execution count/GB-seconds (see calc_function_app_lines), so reporting this as
        # a real, computed $0.00 is correct -- it is NOT a gap, and must not be confused with the
        # "unavailable" fallback below (which means this PoC couldn't price a tier it expected to bill).
        return UsageCostLine(
            **common, category="App Service Plan", method="computed", amount_usd=0.0,
            note=f"{raw.sku_tier} tier ({raw.sku_name}) has no per-hour serverFarm charge -- Consumption/Flex "
            f"Consumption plans are billed entirely via the linked Function App's execution count/GB-seconds "
            f"(see the Function App -- executions/GB-seconds lines for this app), not via the plan itself.",
        )
    hours = hours_of_overlap(period_start, period_end, raw.created_at)
    existence_confirmed = raw.created_at is not None
    rate, rate_note = _asp_hourly_rate(raw.sku_tier, raw.sku_name, raw.location, raw.is_linux, retail)
    if rate is None:
        return UsageCostLine(**common, category="App Service Plan", method="unavailable", amount_usd=None, note=rate_note)
    amount = hours * rate * raw.capacity
    method = "computed" if existence_confirmed else "assumed"
    existence_note = (
        f"Existed since {raw.created_at.isoformat()}." if existence_confirmed
        else "No systemData.createdAt -- assumed it existed for the whole period, NOT independently confirmed."
    )
    return UsageCostLine(
        **common, category="App Service Plan", method=method, amount_usd=amount,
        note=f"{hours:.1f}h x ${rate:.4f}/hr x {raw.capacity} instance(s) ({raw.sku_name}, {raw.sku_tier}). {existence_note} {rate_note}",
    )


# ==========================================================================
# Category 6: Function Apps, Consumption plan (Microsoft.Web/sites)
# ==========================================================================

@dataclass
class RawFunctionApp:
    resource_id: str
    name: str
    resource_group: str
    location: str
    is_linux: bool
    execution_count: Optional[float] = None
    execution_units_mb_ms: Optional[float] = None


def fetch_function_app(arm: ARMClient, resource_id: str, period_start: datetime, period_end: datetime) -> RawFunctionApp:
    data = arm.get(resource_id, WEB_API_VERSION)
    props = data.get("properties", {})
    kind = (data.get("kind") or "").lower()
    is_linux = bool(props.get("reserved")) or "linux" in kind

    execution_count = None
    execution_units = None
    if not is_linux:
        timespan = f"{_iso(period_start)}/{_iso(period_end)}"
        try:
            # Confirmed live 2026-07-20: requesting FunctionExecutionCount and FunctionExecutionUnits
            # together in one comma-separated metricnames= call fails outright ("Failed to find metric
            # configuration ... Valid metrics: Requests,BytesReceived,..."), even though each one
            # individually is a valid, queryable metric on this resource -- two separate calls are required.
            count_m = arm.query_metrics(resource_id, ["FunctionExecutionCount"], "Total", timespan)
            units_m = arm.query_metrics(resource_id, ["FunctionExecutionUnits"], "Total", timespan)
            execution_count = _sum_of_series(_extract_metric_series(count_m, "FunctionExecutionCount"), "total")
            execution_units = _sum_of_series(_extract_metric_series(units_m, "FunctionExecutionUnits"), "total")
        except Exception:
            execution_count = None
            execution_units = None

    return RawFunctionApp(
        resource_id=resource_id,
        name=data.get("name", resource_id),
        resource_group=_rg_from_id(resource_id),
        location=_normalize_region(data.get("location", "")),
        is_linux=is_linux,
        execution_count=execution_count,
        execution_units_mb_ms=execution_units,
    )


def _function_meter_rate(meter_name: str, region: str, retail: RetailPriceCache) -> tuple[Optional[float], str]:
    odata = f"serviceName eq 'Functions' and armRegionName eq '{region}' and productName eq 'Functions' and type eq 'Consumption'"
    items = retail.query(odata)
    paid_tier = [i for i in items if i.get("meterName") == meter_name and i.get("tierMinimumUnits", 0) > 0]
    matches = paid_tier or [i for i in items if i.get("meterName") == meter_name]
    if len(matches) == 1:
        return float(matches[0]["retailPrice"]), f"Matched meter {meter_name!r} ({region})."
    return None, f"{len(matches)} Retail Prices meter(s) matched {meter_name!r} in {region} (need exactly 1)."


def calc_function_app_lines(raw: RawFunctionApp, retail: RetailPriceCache, period_start: datetime, period_end: datetime) -> list[UsageCostLine]:
    common = dict(resource_name=raw.name, resource_group=raw.resource_group, resource_type=RT_SITE)
    plan_caveat = (
        " (Assumes this app is genuinely on a Consumption/Flex plan -- if it's actually on a Premium/Dedicated "
        "plan, its real cost is already covered by that plan's App Service Plan line elsewhere, and this figure "
        "would double-count; this PoC does not cross-check serverFarmId's own plan type.)"
    )
    if raw.is_linux:
        return [
            UsageCostLine(
                **common, category="Function App (Consumption) -- execution", method="unavailable", amount_usd=None,
                note="Linux Consumption Function Apps do not expose FunctionExecutionCount/FunctionExecutionUnits "
                "metrics -- Microsoft's own docs state these metrics \"aren't available when your function app "
                "runs on Linux in a Consumption plan.\" Not queried at all (querying would silently return "
                "empty/zero, which this PoC refuses to present as a real answer). See module docstring.",
            )
        ]
    if raw.execution_count is None or raw.execution_units_mb_ms is None:
        return [
            UsageCostLine(**common, category="Function App (Consumption) -- execution", method="unavailable", amount_usd=None,
                          note="FunctionExecutionCount/FunctionExecutionUnits Monitor metric query failed.")
        ]
    lines = []
    gb_seconds = raw.execution_units_mb_ms / 1_024_000.0
    exec_rate, exec_note = _function_meter_rate("Standard Execution Time", raw.location, retail)
    if exec_rate is not None:
        lines.append(
            UsageCostLine(
                **common, category="Function App -- GB-seconds", method="approximate", amount_usd=gb_seconds * exec_rate,
                note=f"APPROXIMATE: {gb_seconds:,.2f} GB-s (app-level total, not summed per-function) x ${exec_rate:.8f}/GB-s. "
                f"Monthly free grant not modeled -- this multiplies raw usage by the post-free-grant rate "
                f"directly, which overstates cost for usage below the free grant.{plan_caveat} {exec_note}",
            )
        )
    else:
        lines.append(UsageCostLine(**common, category="Function App -- GB-seconds", method="unavailable", amount_usd=None, note=exec_note))

    count_rate, count_note = _function_meter_rate("Standard Total Executions", raw.location, retail)
    if count_rate is not None:
        per_execution = count_rate / 10.0
        lines.append(
            UsageCostLine(
                **common, category="Function App -- executions", method="approximate", amount_usd=raw.execution_count * per_execution,
                note=f"APPROXIMATE: {raw.execution_count:,.0f} executions (app-level total) x ${per_execution:.7f}/execution. "
                f"Monthly free grant not modeled.{plan_caveat} {count_note}",
            )
        )
    else:
        lines.append(UsageCostLine(**common, category="Function App -- executions", method="unavailable", amount_usd=None, note=count_note))
    return lines


# ==========================================================================
# Category 7: Static Web Apps
# ==========================================================================

@dataclass
class RawStaticWebApp:
    resource_id: str
    name: str
    resource_group: str
    location: str
    sku_tier: str
    bytes_sent: Optional[float] = None


def fetch_static_web_app(arm: ARMClient, resource_id: str, period_start: datetime, period_end: datetime) -> RawStaticWebApp:
    data = arm.get(resource_id, WEB_API_VERSION)
    sku = data.get("sku", {})
    bytes_sent = None
    try:
        timespan = f"{_iso(period_start)}/{_iso(period_end)}"
        m = arm.query_metrics(resource_id, ["BytesSent"], "Total", timespan)
        bytes_sent = _sum_of_series(_extract_metric_series(m, "BytesSent"), "total")
    except Exception:
        bytes_sent = None
    return RawStaticWebApp(
        resource_id=resource_id,
        name=data.get("name", resource_id),
        resource_group=_rg_from_id(resource_id),
        location=_normalize_region(data.get("location", "")),
        sku_tier=sku.get("tier") or sku.get("name", "Free"),
        bytes_sent=bytes_sent,
    )


# Static Web Apps has NO pricing at all in some regions (confirmed live
# 2026-07-20: Central India returns zero rows for productName 'Static Web
# Apps') -- these are tried, in order, as a documented fallback.
STATIC_WEB_APPS_FALLBACK_REGIONS = ["eastus2", "westus2", "centralus"]


def _static_web_apps_query(region: str, tier: str, retail: RetailPriceCache) -> list[dict]:
    odata = (
        f"serviceName eq 'Azure App Service' and armRegionName eq '{region}' and productName eq 'Static Web Apps' "
        f"and skuName eq '{tier}' and type eq 'Consumption'"
    )
    return retail.query(odata)


def _static_web_app_monthly_rate(tier: str, region: str, retail: RetailPriceCache) -> tuple[Optional[float], str, Optional[str]]:
    if tier.lower() == "free":
        return 0.0, "Free tier has no charge.", region
    items = _static_web_apps_query(region, tier, retail)
    matches = [i for i in items if i.get("meterName") == f"{tier} App"]
    if len(matches) == 1:
        return float(matches[0]["retailPrice"]), f"Matched meter {matches[0]['meterName']!r} ({region}).", region
    if not items:
        for fb in STATIC_WEB_APPS_FALLBACK_REGIONS:
            if fb == region:
                continue
            fb_items = _static_web_apps_query(fb, tier, retail)
            fb_matches = [i for i in fb_items if i.get("meterName") == f"{tier} App"]
            if len(fb_matches) == 1:
                return (
                    float(fb_matches[0]["retailPrice"]),
                    f"No Static Web Apps pricing published for region {region!r} (confirmed gap -- e.g. Central "
                    f"India has none at all) -- used fallback region {fb!r}'s rate instead: "
                    f"{fb_matches[0]['meterName']!r} = ${fb_matches[0]['retailPrice']}.",
                    fb,
                )
        return None, f"No Static Web Apps rate found for {region!r} or any documented fallback region {STATIC_WEB_APPS_FALLBACK_REGIONS}.", None
    return None, f"{len(matches)} Retail Prices meter(s) matched tier {tier!r} in {region} (need exactly 1).", None


def _static_web_app_bandwidth_rate(region: str, tier: str, retail: RetailPriceCache) -> tuple[Optional[float], str]:
    items = _static_web_apps_query(region, tier, retail)
    matches = [i for i in items if "Bandwidth" in i.get("meterName", "") and i.get("tierMinimumUnits", 0) > 0]
    if len(matches) == 1:
        return float(matches[0]["retailPrice"]), f"Matched meter {matches[0]['meterName']!r} ({region}), first paid bandwidth tier."
    return None, f"{len(matches)} Retail Prices meter(s) matched bandwidth overage in {region} (need exactly 1)."


def calc_static_web_app_lines(raw: RawStaticWebApp, retail: RetailPriceCache, period_start: datetime, period_end: datetime) -> list[UsageCostLine]:
    common = dict(resource_name=raw.name, resource_group=raw.resource_group, resource_type=RT_STATIC_SITE)
    lines = []
    days_in_period = (period_end - period_start).total_seconds() / 86400.0
    rate, rate_note, resolved_region = _static_web_app_monthly_rate(raw.sku_tier, raw.location, retail)
    if rate is None:
        lines.append(UsageCostLine(**common, category="Static Web App -- tier", method="unavailable", amount_usd=None, note=rate_note))
    else:
        amount = rate * (days_in_period / 30.0)
        lines.append(
            UsageCostLine(
                **common, category="Static Web App -- tier", method="computed", amount_usd=amount,
                note=f"{raw.sku_tier} tier, prorated {days_in_period:.1f}/30 days of ${rate:.2f}/mo. {rate_note}",
            )
        )

    if raw.bytes_sent is None:
        lines.append(
            UsageCostLine(**common, category="Static Web App -- bandwidth overage", method="unavailable", amount_usd=None,
                          note="BytesSent Monitor metric query failed or returned no data points.")
        )
    elif raw.sku_tier.lower() == "free" or resolved_region is None:
        lines.append(
            UsageCostLine(**common, category="Static Web App -- bandwidth overage", method="unavailable", amount_usd=None,
                          note="No resolved region/tier to price bandwidth against (Free tier has no bandwidth meter, or the tier rate itself was unavailable above).")
        )
    else:
        gb = raw.bytes_sent / (1024 ** 3)
        bw_rate, bw_note = _static_web_app_bandwidth_rate(resolved_region, raw.sku_tier, retail)
        if bw_rate is None:
            lines.append(UsageCostLine(**common, category="Static Web App -- bandwidth overage", method="unavailable", amount_usd=None, note=bw_note))
        else:
            lines.append(
                UsageCostLine(
                    **common, category="Static Web App -- bandwidth overage", method="approximate", amount_usd=gb * bw_rate,
                    note=f"APPROXIMATE: {gb:,.3f} GB (BytesSent, origin) x ${bw_rate:.3f}/GB. Microsoft's docs don't "
                    f"confirm whether BytesSent (origin) or CDN-edge bandwidth is what's actually billed -- treat "
                    f"this as an estimate, not an exact figure. Free included-bandwidth allowance not modeled. {bw_note}",
                )
            )
    return lines


# ==========================================================================
# Category 8: Log Analytics workspaces
# ==========================================================================

@dataclass
class RawLogAnalyticsWorkspace:
    resource_id: str
    name: str
    resource_group: str
    location: str
    workspace_customer_id: str
    billable_gb: Optional[float] = None
    query_error: Optional[str] = None


def fetch_log_analytics_workspace(arm: ARMClient, log_client: LogAnalyticsQueryClient, resource_id: str, period_start: datetime, period_end: datetime) -> RawLogAnalyticsWorkspace:
    data = arm.get(resource_id, LOG_ANALYTICS_API_VERSION)
    workspace_customer_id = data.get("properties", {}).get("customerId", "")
    # `ago()` in Kusto is evaluated relative to QUERY EXECUTION time ("now"), not
    # the requested report period -- a fixed `ago(32d)` prefilter silently drops
    # any Usage-table row whose TimeGenerated is older than (now - 32d), which
    # undercounts billable GB whenever this script is run more than ~32 days
    # after the requested period (e.g. re-running for a past month). The
    # StartTime/EndTime filter below is what actually scopes the query to the
    # requested period; `ago()` here is only a partition-pruning prefilter, so
    # it must be computed from how far back period_start actually is (plus a
    # safety margin for TimeGenerated/StartTime skew), not a hardcoded constant,
    # so it always covers the full requested period regardless of when the
    # script is run.
    now = datetime.now(timezone.utc)
    lookback_days = max(32, (now - period_start).days + 7)
    kusto = (
        "Usage\n"
        f"| where TimeGenerated > ago({lookback_days}d)\n"
        f"| where StartTime >= datetime({_iso(period_start)}) and EndTime < datetime({_iso(period_end)})\n"
        "| where IsBillable == true\n"
        "| summarize BillableDataGB = sum(Quantity) / 1000. by bin(StartTime, 1d)"
    )
    billable_gb = None
    query_error = None
    try:
        result = log_client.query(workspace_customer_id, kusto)
        billable_gb = _sum_kusto_column(result, "BillableDataGB")
    except Exception as e:
        query_error = f"{type(e).__name__}: {e}"
    return RawLogAnalyticsWorkspace(
        resource_id=resource_id,
        name=data.get("name", resource_id),
        resource_group=_rg_from_id(resource_id),
        location=_normalize_region(data.get("location", "")),
        workspace_customer_id=workspace_customer_id,
        billable_gb=billable_gb,
        query_error=query_error,
    )


def _log_analytics_ingestion_rate(region: str, retail: RetailPriceCache) -> tuple[Optional[float], str]:
    odata = (
        f"serviceName eq 'Log Analytics' and armRegionName eq '{region}' and productName eq 'Log Analytics' "
        f"and skuName eq 'Standard' and type eq 'Consumption'"
    )
    items = retail.query(odata)
    matches = [i for i in items if i.get("meterName") == "Standard Data Analyzed"]
    if len(matches) == 1:
        return float(matches[0]["retailPrice"]), f"Matched meter {matches[0]['meterName']!r} ({region})."
    return None, f"{len(matches)} Retail Prices meter(s) matched Log Analytics PAYG ingestion in {region} (need exactly 1)."


def calc_log_analytics_line(raw: RawLogAnalyticsWorkspace, retail: RetailPriceCache, period_start: datetime, period_end: datetime) -> UsageCostLine:
    common = dict(resource_name=raw.name, resource_group=raw.resource_group, resource_type=RT_LOG_ANALYTICS_WORKSPACE)
    if raw.query_error is not None:
        return UsageCostLine(
            **common, category="Log Analytics -- data ingestion", method="unavailable", amount_usd=None,
            note=f"Log Analytics Usage-table Kusto query failed: {raw.query_error}",
        )
    rate, rate_note = _log_analytics_ingestion_rate(raw.location, retail)
    if rate is None:
        return UsageCostLine(**common, category="Log Analytics -- data ingestion", method="unavailable", amount_usd=None, note=rate_note)
    amount = (raw.billable_gb or 0.0) * rate
    return UsageCostLine(
        **common, category="Log Analytics -- data ingestion", method="computed", amount_usd=amount,
        note=f"{raw.billable_gb or 0.0:,.3f} billable GB (sum of Usage table's daily BillableDataGB, IsBillable==true) "
        f"x ${rate:.2f}/GB. Pay-as-you-go rate only -- commitment-tier discounts not modeled. {rate_note}",
    )


# ==========================================================================
# Category 9: Standalone Virtual Machines (Microsoft.Compute/virtualMachines)
# and Category 10: AKS node-pool VMs (same billing model, applied to VMSS
# instances living inside an AKS cluster's MC_* node resource group) --
# billed hours come from the Activity Log's start/deallocate events, NEVER
# from Monitor metrics (Microsoft's own docs warn against using metrics as a
# power-state proxy: a deallocated VM just stops emitting data points,
# indistinguishable from a monitoring gap).
# ==========================================================================

ACTIVITY_LOG_RETENTION_DAYS = 90  # documented default; confirmed live 2026-07-20 this subscription has real
# events within this window (e.g. android-app-crawler's deallocate/action events on 2026-07-14) and zero events
# for a same-shaped query on a period fully inside the window too (period 2026-06 for every VM tested) -- i.e.
# a query returning zero events is NOT on its own proof of "outside retention", hence the explicit date check below.


@dataclass
class RawVirtualMachine:
    resource_id: str
    name: str
    resource_group: str
    resource_type: str  # RT_VM or RT_VMSS_VM -- kept distinct so the report shows which billing path found it
    category_label: str  # "Virtual Machine" or "AKS node pool VM (<cluster>/<pool>)"
    location: str
    vm_size: str
    os_type: str  # "Linux" | "Windows" | "" (unknown -- ARM didn't expose storageProfile.osDisk.osType)
    activity_log_events: Optional[list[dict]] = None  # None => the Activity Log query itself failed (exception)
    activity_log_outside_retention: bool = False  # True => period_start predates (now - 90d); see calc_vm_line


def _is_vm_start_deallocate(event: dict) -> bool:
    """Filters to Microsoft.Compute/virtualMachines(ScaleSets/virtualMachines)/{start,deallocate}/action events
    that actually SUCCEEDED -- confirmed live 2026-07-20 that a single logical stop/start also emits
    'Accepted'/'Started' status rows for the same operationName, which must be excluded or every toggle would
    be triple-counted."""
    op = event.get("operationName", {})
    op_value = (op.get("value") if isinstance(op, dict) else op) or ""
    status = event.get("status", {})
    status_value = (status.get("value") if isinstance(status, dict) else status) or ""
    if status_value != "Succeeded":
        return False
    return op_value.endswith("/start/action") or op_value.endswith("/deallocate/action")


def _fetch_vm_common(
    arm: ARMClient, subscription_id: str, resource_id: str, period_start: datetime, period_end: datetime,
    resource_type: str, category_label: str,
) -> RawVirtualMachine:
    data = arm.get(resource_id, COMPUTE_API_VERSION)
    props = data.get("properties", {})
    vm_size = props.get("hardwareProfile", {}).get("vmSize") or data.get("sku", {}).get("name", "")
    os_type = props.get("storageProfile", {}).get("osDisk", {}).get("osType", "")

    activity_log_events: Optional[list[dict]] = None
    try:
        events = arm.activity_log_events(subscription_id, resource_id, _iso(period_start), _iso(period_end))
        activity_log_events = [e for e in events if _is_vm_start_deallocate(e)]
    except Exception:
        activity_log_events = None

    retention_cutoff = datetime.now(timezone.utc) - timedelta(days=ACTIVITY_LOG_RETENTION_DAYS)
    outside_retention = period_start < retention_cutoff

    return RawVirtualMachine(
        resource_id=resource_id,
        name=data.get("name", resource_id),
        resource_group=_rg_from_id(resource_id),
        resource_type=resource_type,
        category_label=category_label,
        location=_normalize_region(data.get("location", "")),
        vm_size=vm_size,
        os_type=os_type,
        activity_log_events=activity_log_events,
        activity_log_outside_retention=outside_retention,
    )


def fetch_standalone_vm(arm: ARMClient, subscription_id: str, resource_id: str, period_start: datetime, period_end: datetime) -> RawVirtualMachine:
    return _fetch_vm_common(arm, subscription_id, resource_id, period_start, period_end, RT_VM, "Virtual Machine")


def fetch_vmss_instance(
    arm: ARMClient, subscription_id: str, resource_id: str, period_start: datetime, period_end: datetime,
    aks_cluster_name: str, vmss_name: str,
) -> RawVirtualMachine:
    label = f"AKS node pool VM ({aks_cluster_name}/{vmss_name})"
    return _fetch_vm_common(arm, subscription_id, resource_id, period_start, period_end, RT_VMSS_VM, label)


def _vm_hourly_rate(vm_size: str, os_type: str, region: str, retail: RetailPriceCache) -> tuple[Optional[float], str]:
    if not vm_size:
        return None, "No hardwareProfile.vmSize (or sku.name) on this VM -- can't build a Retail Prices filter."
    if not os_type:
        return None, (
            "properties.storageProfile.osDisk.osType is missing on this VM -- refusing to guess Windows vs Linux "
            "pricing (Windows carries a real ~$0.37/hr surcharge for common SKUs; a wrong guess would misprice it)."
        )
    is_windows = os_type.lower() == "windows"
    # armSkuName is an EXACT match to ARM's hardwareProfile.vmSize (e.g. 'Standard_F8') -- confirmed live
    # 2026-07-20 this is far more reliable than trying to parse productName/skuName combos the way the
    # PostgreSQL category has to (VM series naming is much less regular: A/B/D/E/F series, v2/v3/v5/v6,
    # a/d/s/p/l modifiers in varying order). serviceName is deliberately NOT filtered on here -- confirmed
    # live this VM size also shows up under unrelated services (HDInsight, Cloud Services) that must be
    # excluded by productName instead (see is_candidate below), not by serviceName.
    odata = f"armRegionName eq '{region}' and armSkuName eq '{vm_size}' and type eq 'Consumption'"
    items = retail.query(odata)

    def is_candidate(i: dict) -> bool:
        product = i.get("productName", "")
        if not product.startswith("Virtual Machines"):
            return False  # excludes 'Cloud Services <Series>', 'HDInsight <Series>', etc. -- confirmed live
        # these share the same armSkuName/skuName as the real VM meter for several of this subscription's SKUs
        has_windows = "windows" in product.lower()
        if has_windows != is_windows:
            return False
        meter = i.get("meterName", "").lower()
        return "spot" not in meter and "low priority" not in meter

    matches = [i for i in items if is_candidate(i)]
    if len(matches) == 1:
        m = matches[0]
        return float(m["retailPrice"]), f"Matched meter {m['meterName']!r} under {m['productName']!r} ({region}, on-demand)."
    return None, (
        f"{len(matches)} Retail Prices meter(s) matched VM size {vm_size!r} ({'Windows' if is_windows else 'Linux'}) "
        f"on-demand in {region} (need exactly 1, out of {len(items)} candidate rows)."
    )


def calc_vm_line(raw: RawVirtualMachine, retail: RetailPriceCache, period_start: datetime, period_end: datetime) -> UsageCostLine:
    common = dict(resource_name=raw.name, resource_group=raw.resource_group, resource_type=raw.resource_type)
    total_hours = (period_end - period_start).total_seconds() / 3600.0
    retention_cutoff = datetime.now(timezone.utc) - timedelta(days=ACTIVITY_LOG_RETENTION_DAYS)

    if raw.activity_log_events is None:
        hours = total_hours
        method = "assumed"
        existence_note = (
            "Activity Log query failed (exception) -- could not confirm actual running hours one way or the "
            "other; assumed running for the whole period, matching this file's existing no-createdAt assumption "
            "pattern elsewhere (see Redis/App Service Plan categories)."
        )
    elif raw.activity_log_events:
        hours = reconcile_running_hours_from_activity_log(raw.activity_log_events, period_start, period_end)
        method = "computed"
        existence_note = f"Reconciled from {len(raw.activity_log_events)} succeeded start/deallocate Activity Log event(s) in this period."
    elif raw.activity_log_outside_retention:
        hours = total_hours
        method = "assumed"
        existence_note = (
            f"Activity Log query succeeded but returned zero start/deallocate events because this period "
            f"(starting {period_start.date().isoformat()}) predates the Activity Log's {ACTIVITY_LOG_RETENTION_DAYS}-"
            f"day retention window (now - {ACTIVITY_LOG_RETENTION_DAYS}d = {retention_cutoff.date().isoformat()}) -- "
            f"the log genuinely cannot confirm power state that far back. This is NOT the same as confirming the VM "
            f"never toggled; assumed running for the whole period."
        )
    else:
        hours = total_hours
        method = "assumed"
        existence_note = (
            "Activity Log query succeeded, fully within its 90-day retention window, and found zero start/"
            "deallocate events for this VM in this period -- genuinely no stop/start events found (as opposed to "
            "a retention-window gap this script can't see past). Assumed running for the whole period (no "
            "evidence of downtime, but not positively confirmed by an uptime signal either)."
        )

    rate, rate_note = _vm_hourly_rate(raw.vm_size, raw.os_type, raw.location, retail)
    if rate is None:
        return UsageCostLine(**common, category=raw.category_label, method="unavailable", amount_usd=None, note=f"{existence_note} {rate_note}")
    amount = hours * rate
    return UsageCostLine(
        **common, category=raw.category_label, method=method, amount_usd=amount,
        note=f"{hours:.1f}h x ${rate:.4f}/hr ({raw.vm_size}, {raw.os_type or 'OS unknown'}, {raw.location}). {existence_note} {rate_note}",
    )


# ==========================================================================
# Category 11: AKS control-plane tier (Microsoft.ContainerService/managedClusters)
# -- sku.tier is a TOP-LEVEL property (not nested under properties). Free has
# no control-plane charge at all; Standard/Premium are flat hourly rates.
# ==========================================================================

@dataclass
class RawAksCluster:
    resource_id: str
    name: str
    resource_group: str
    location: str
    sku_tier: str
    node_resource_group: str
    created_at: Optional[datetime] = None


def fetch_aks_cluster(arm: ARMClient, resource_id: str) -> RawAksCluster:
    data = arm.get(resource_id, AKS_API_VERSION)
    sku = data.get("sku", {})  # top-level, NOT properties.sku -- confirmed live 2026-07-20
    created_at = _parse_arm_datetime(data.get("systemData", {}).get("createdAt"))
    return RawAksCluster(
        resource_id=resource_id,
        name=data.get("name", resource_id),
        resource_group=_rg_from_id(resource_id),
        location=_normalize_region(data.get("location", "")),
        sku_tier=sku.get("tier", "Free"),
        node_resource_group=data.get("properties", {}).get("nodeResourceGroup", ""),
        created_at=created_at,
    )


def _aks_tier_hourly_rate(tier: str, region: str, retail: RetailPriceCache) -> tuple[Optional[float], str]:
    tier_l = tier.lower()
    odata = f"serviceName eq 'Azure Kubernetes Service' and armRegionName eq '{region}' and productName eq 'Azure Kubernetes Service' and type eq 'Consumption'"
    items = retail.query(odata)
    uptime_matches = [i for i in items if i.get("meterName") == "Standard Uptime SLA"]
    if len(uptime_matches) != 1:
        return None, f"{len(uptime_matches)} Retail Prices meter(s) matched 'Standard Uptime SLA' in {region} (need exactly 1, out of {len(items)} rows)."
    base_rate = float(uptime_matches[0]["retailPrice"])
    if tier_l == "standard":
        return base_rate, f"Matched meter 'Standard Uptime SLA' (${base_rate:.4f}/hr, {region}) -- confirmed live against the Retail Prices API, not assumed from prior research."
    if tier_l == "premium":
        lts_matches = [i for i in items if i.get("meterName") == "Standard Long Term Support"]
        if len(lts_matches) != 1:
            return None, f"{len(lts_matches)} Retail Prices meter(s) matched the Premium/LTS add-on rate in {region} (need exactly 1)."
        lts_rate = float(lts_matches[0]["retailPrice"])
        return base_rate + lts_rate, (
            f"Matched 'Standard Uptime SLA' (${base_rate:.4f}/hr) + 'Standard Long Term Support' add-on "
            f"(${lts_rate:.4f}/hr) = ${base_rate + lts_rate:.4f}/hr ({region}). NOT live-verified against a real "
            f"Premium-tier cluster in this subscription (both real AKS clusters found here are Free tier) -- "
            f"the Standard-tier base rate and the LTS add-on meter are each individually confirmed live, but "
            f"their combination for Premium specifically is this PoC's interpretation of Microsoft's pricing "
            f"model, not directly observed."
        )
    return None, f"sku.tier {tier!r} isn't Free/Standard/Premium -- not in this PoC's known AKS tier mapping."


def calc_aks_control_plane_line(raw: RawAksCluster, retail: RetailPriceCache, period_start: datetime, period_end: datetime) -> UsageCostLine:
    common = dict(resource_name=raw.name, resource_group=raw.resource_group, resource_type=RT_AKS)
    if raw.sku_tier.lower() == "free":
        return UsageCostLine(
            **common, category="AKS control plane", method="computed", amount_usd=0.0,
            note=f"sku.tier={raw.sku_tier!r} -- Free tier has no per-hour control-plane charge (confirmed: this is a "
            f"real $0.00, not a gap -- Free-tier AKS clusters are billed purely on their node-pool VMs, see the "
            f"AKS node pool VM lines for this cluster).",
        )
    hours = hours_of_overlap(period_start, period_end, raw.created_at)
    existence_confirmed = raw.created_at is not None
    rate, rate_note = _aks_tier_hourly_rate(raw.sku_tier, raw.location, retail)
    if rate is None:
        return UsageCostLine(**common, category="AKS control plane", method="unavailable", amount_usd=None, note=rate_note)
    amount = hours * rate
    method = "computed" if existence_confirmed else "assumed"
    existence_note = (
        f"Existed since {raw.created_at.isoformat()} (systemData.createdAt)." if existence_confirmed
        else "No systemData.createdAt on this resource -- assumed it existed for the whole period, NOT independently confirmed."
    )
    return UsageCostLine(
        **common, category="AKS control plane", method=method, amount_usd=amount,
        note=f"{hours:.1f}h x ${rate:.4f}/hr (sku.tier={raw.sku_tier}). {existence_note} {rate_note}",
    )


# ==========================================================================
# Category 12: Container Apps -- billed vCPU/GiB-seconds (Consumption plan).
# Previously entirely out of scope (see old Category 9 note, now removed).
# Attempted here: Replicas metric (real, measured avg active-replica count)
# x configured cpu/memory per replica (real, from the ARM resource's own
# template) x seconds in period. Priced entirely at the ACTIVE-usage
# Consumption rate (not the lower Idle rate) because Azure Monitor's
# Replicas metric does not distinguish active-vs-idle replica-time -- see
# calc_container_app_lines for why this makes the whole category APPROXIMATE
# rather than falsely precise.
# ==========================================================================

@dataclass
class RawContainerApp:
    resource_id: str
    name: str
    resource_group: str
    location: str
    total_cpu_per_replica: Optional[float] = None  # sum of resources.cpu across template.containers; None => unparseable
    total_memory_gib_per_replica: Optional[float] = None  # sum of resources.memory (parsed 'NGi' -> N); None => unparseable
    avg_replicas: Optional[float] = None  # None => Replicas Monitor metric query failed or returned no data points


_CONTAINERAPP_MEMORY_RE = re.compile(r"^([\d.]+)Gi$")


def _parse_container_apps_memory_gib(mem: object) -> Optional[float]:
    if not mem or not isinstance(mem, str):
        return None
    m = _CONTAINERAPP_MEMORY_RE.match(mem.strip())
    return float(m.group(1)) if m else None


def fetch_container_app(arm: ARMClient, resource_id: str, period_start: datetime, period_end: datetime) -> RawContainerApp:
    data = arm.get(resource_id, CONTAINERAPP_API_VERSION)
    containers = (data.get("properties", {}).get("template", {}) or {}).get("containers", []) or []
    total_cpu = 0.0
    total_mem = 0.0
    parse_ok = bool(containers)
    for c in containers:
        res = c.get("resources", {}) or {}
        cpu = res.get("cpu")
        mem_gib = _parse_container_apps_memory_gib(res.get("memory"))
        if cpu is None or mem_gib is None:
            parse_ok = False
            continue
        total_cpu += float(cpu)
        total_mem += mem_gib

    avg_replicas: Optional[float] = None
    try:
        timespan = f"{_iso(period_start)}/{_iso(period_end)}"
        m = arm.query_metrics(resource_id, ["Replicas"], "Average", timespan)
        avg_replicas = _average_of_series(_extract_metric_series(m, "Replicas"), "average")
    except Exception:
        avg_replicas = None

    return RawContainerApp(
        resource_id=resource_id,
        name=data.get("name", resource_id),
        resource_group=_rg_from_id(resource_id),
        location=_normalize_region(data.get("location", "")),
        total_cpu_per_replica=(total_cpu if parse_ok else None),
        total_memory_gib_per_replica=(total_mem if parse_ok else None),
        avg_replicas=avg_replicas,
    )


def _container_apps_consumption_rates(region: str, retail: RetailPriceCache) -> tuple[Optional[float], Optional[float], str]:
    odata = f"serviceName eq 'Azure Container Apps' and armRegionName eq '{region}' and type eq 'Consumption'"
    items = retail.query(odata)
    vcpu_matches = [i for i in items if i.get("meterName") == "Standard vCPU Active Usage"]
    mem_matches = [i for i in items if i.get("meterName") == "Standard Memory Active Usage"]
    if len(vcpu_matches) == 1 and len(mem_matches) == 1:
        vcpu_rate, mem_rate = float(vcpu_matches[0]["retailPrice"]), float(mem_matches[0]["retailPrice"])
        return vcpu_rate, mem_rate, (
            f"Matched meters 'Standard vCPU Active Usage' (${vcpu_rate:.6f}/vCPU-s) and 'Standard Memory Active "
            f"Usage' (${mem_rate:.6f}/GiB-s) ({region}, Consumption plan)."
        )
    return None, None, (
        f"{len(vcpu_matches)} vCPU-active and {len(mem_matches)} memory-active Retail Prices meter(s) matched Azure "
        f"Container Apps Consumption in {region} (need exactly 1 each, out of {len(items)} candidate rows)."
    )


def calc_container_app_lines(raw: RawContainerApp, retail: RetailPriceCache, period_start: datetime, period_end: datetime) -> list[UsageCostLine]:
    common = dict(resource_name=raw.name, resource_group=raw.resource_group, resource_type=RT_CONTAINERAPP)
    if raw.avg_replicas is None:
        return [
            UsageCostLine(**common, category="Container App -- vCPU/GiB-seconds", method="unavailable", amount_usd=None,
                          note="Replicas Monitor metric query failed or returned no data points.")
        ]
    if raw.total_cpu_per_replica is None or raw.total_memory_gib_per_replica is None:
        return [
            UsageCostLine(
                **common, category="Container App -- vCPU/GiB-seconds", method="unavailable", amount_usd=None,
                note="Could not parse properties.template.containers[].resources.cpu/.memory for this app (no "
                "containers found, or a memory string not matching the expected '<N>Gi' shape).",
            )
        ]
    seconds = (period_end - period_start).total_seconds()
    vcpu_seconds = raw.avg_replicas * raw.total_cpu_per_replica * seconds
    gib_seconds = raw.avg_replicas * raw.total_memory_gib_per_replica * seconds
    vcpu_rate, mem_rate, rate_note = _container_apps_consumption_rates(raw.location, retail)
    if vcpu_rate is None:
        return [UsageCostLine(**common, category="Container App -- vCPU/GiB-seconds", method="unavailable", amount_usd=None, note=rate_note)]
    amount = vcpu_seconds * vcpu_rate + gib_seconds * mem_rate
    return [
        UsageCostLine(
            **common, category="Container App -- vCPU/GiB-seconds", method="approximate", amount_usd=amount,
            note=f"APPROXIMATE (upper bound, not exact): avg {raw.avg_replicas:.2f} replica(s) (real Replicas Monitor "
            f"metric) x {raw.total_cpu_per_replica:.2f} configured vCPU x {seconds:,.0f}s = {vcpu_seconds:,.0f} "
            f"vCPU-s x ${vcpu_rate:.6f}, and x {raw.total_memory_gib_per_replica:.2f} configured GiB = "
            f"{gib_seconds:,.0f} GiB-s x ${mem_rate:.6f}. UNCERTAIN PART: this is priced entirely at the ACTIVE-"
            f"usage Consumption rate, never the lower Idle rate, because the Replicas metric reports total running "
            f"replica-count only and does not distinguish time a replica spent actively processing requests from "
            f"time it sat idle (scaled up but not serving traffic) -- real Azure Container Apps billing charges "
            f"less for idle replica-seconds, so this number is a real, measured-replica-count-based figure but is "
            f"a genuine upper bound, not the exact billed amount. Also only reflects the CURRENT "
            f"properties.template container resources -- if the app's cpu/memory allocation changed mid-period, "
            f"earlier billed time used a different (unrecorded) value. {rate_note}",
        )
    ]


# ==========================================================================
# Category 13: explicitly out of scope -- surfaced loudly, never omitted.
# Container Apps moved OUT of this list (see Category 12 above, now
# attempted for real) -- Azure Databricks DBU consumption is the one
# remaining item, and even that is now build-only rather than a flat
# "won't attempt": fetch_databricks_dbu_usage actually implements the
# Statement Execution API call, gated behind DATABRICKS_HOST/DATABRICKS_TOKEN
# env vars this environment genuinely does not have (see .env.example) -- so
# it reliably renders UNAVAILABLE with an explicit "which env var is
# missing" note, which is the CORRECT behavior right now, not a bug.
# ==========================================================================

def fetch_databricks_dbu_usage(period_start: datetime, period_end: datetime, env: Optional[dict] = None) -> UsageCostLine:
    # `env` is injectable (defaults to the real process environment) so --mock can force the
    # "missing env var" path deterministically -- WITHOUT this, if an operator's shell genuinely had
    # DATABRICKS_HOST/DATABRICKS_TOKEN set for unrelated reasons, --mock would silently attempt a real
    # network call here and break this file's "zero network calls in mock mode" guarantee.
    env = os.environ if env is None else env
    common = dict(resource_name="(Databricks workspace)", resource_group="databricks", resource_type="Microsoft.Databricks/workspaces")
    host = env.get("DATABRICKS_HOST", "").strip()
    token = env.get("DATABRICKS_TOKEN", "").strip()
    missing = [name for name, val in (("DATABRICKS_HOST", host), ("DATABRICKS_TOKEN", token)) if not val]
    if missing:
        return UsageCostLine(
            **common, category="Azure Databricks -- DBU consumption", method="unavailable", amount_usd=None,
            note=f"Missing required env var(s): {', '.join(missing)} (see .env.example). This is EXPECTED and "
            f"correct for now, not a bug to chase further -- this PoC deliberately does not guess a "
            f"databricks-instance hostname. Once both are set, this queries Databricks' own system.billing.usage "
            f"system table via the Statement Execution API (POST https://{{DATABRICKS_HOST}}/api/2.0/sql/statements) "
            f"-- a completely separate auth domain from Azure Monitor/ARM.",
        )
    # Both env vars are set -- actually attempt the query (this path is BUILD-ONLY / not live-tested: no real
    # Databricks workspace or token is available in this dev environment to exercise it against).
    import requests

    query = (
        "SELECT sku_name, SUM(usage_quantity) AS total_dbus FROM system.billing.usage "
        f"WHERE usage_date >= DATE'{period_start.date().isoformat()}' AND usage_date < DATE'{period_end.date().isoformat()}' "
        "GROUP BY sku_name"
    )
    try:
        resp = requests.post(
            f"https://{host}/api/2.0/sql/statements",
            headers={"Authorization": f"Bearer {token}"},
            json={"statement": query, "wait_timeout": "30s"},
            timeout=60,
        )
        resp.raise_for_status()
        resp.json()  # parsed only to fail fast on a malformed response; not converted to a $ figure below
    except Exception as e:
        return UsageCostLine(
            **common, category="Azure Databricks -- DBU consumption", method="unavailable", amount_usd=None,
            note=f"DATABRICKS_HOST/DATABRICKS_TOKEN are set, but the Statement Execution API call failed: "
            f"{type(e).__name__}: {e}",
        )
    return UsageCostLine(
        **common, category="Azure Databricks -- DBU consumption", method="unavailable", amount_usd=None,
        note="DATABRICKS_HOST/DATABRICKS_TOKEN are set and the system.billing.usage query succeeded, but this PoC "
        "does not yet convert the returned per-SKU DBU quantities into a dollar figure -- Databricks' own DBU list "
        "prices aren't in Azure's Retail Prices API and this iteration deliberately does not guess/hardcode them "
        "without a real workspace to verify against. BUILD-ONLY per this iteration's scope.",
    )


# ==========================================================================
# Mock data -- --mock makes ZERO network calls. RetailPriceCache(mock=True)
# routes every query() through _mock_retail_lookup below (substring-matched
# on the $filter string, not an exact key, so it doesn't silently break if a
# calc_* function's filter-building shape changes slightly) instead of
# hitting prices.azure.com. Every Raw* object below is fed through the EXACT
# SAME calc_* functions a live run uses -- --mock exercises real honesty-
# labeling logic, not a separately hardcoded "pretend report".
# ==========================================================================

MOCK_SUBSCRIPTION_ID = "00000000-0000-0000-0000-000000000000"


def _mock_retail_lookup(odata_filter: str) -> list[dict]:
    f = odata_filter

    def has(*subs: str) -> bool:
        return all(s in f for s in subs)

    # Redis classic Basic C1
    if has("Redis Cache", "Azure Redis Cache Basic", "skuName eq 'C1'"):
        return [{"meterName": "C1 Cache", "retailPrice": 0.055, "skuName": "C1", "armRegionName": "eastus", "unitOfMeasure": "1 Hour", "tierMinimumUnits": 0, "type": "Consumption"}]
    # Redis Enterprise E10
    if has("Redis Cache", "Azure Redis Cache Enterprise'", "skuName eq 'E10'"):
        return [{"meterName": "E10 Cache", "retailPrice": 0.48, "skuName": "E10", "armRegionName": "eastus", "unitOfMeasure": "1 Hour", "tierMinimumUnits": 0, "type": "Consumption"}]
    # Redis classic Isolated -- deliberately NO match (demonstrates "no rate found")
    if has("Redis Cache", "Azure Redis Cache Isolated"):
        return []
    # PostgreSQL storage
    if has("Az DB for PostgreSQL Flexible Server Storage"):
        return [{"meterName": "Storage Data Stored", "retailPrice": 0.115, "skuName": "Storage", "armRegionName": "eastus", "unitOfMeasure": "1 GB/Month", "tierMinimumUnits": 0, "type": "Consumption"}]
    # PostgreSQL compute (Ddsv4, 4 vCore)
    if has("General Purpose Ddsv4 Series Compute"):
        return [{"meterName": "vCore", "retailPrice": 0.356, "skuName": "4 vCore", "armRegionName": "eastus", "unitOfMeasure": "1 Hour", "tierMinimumUnits": 0, "type": "Consumption"}]
    # Storage account Hot LRS -- capacity + read + write, one shared filter
    if has("General Block Blob v2", "skuName eq 'Hot LRS'"):
        return [
            {"meterName": "Hot LRS Data Stored", "retailPrice": 0.0208, "skuName": "Hot LRS", "armRegionName": "eastus", "unitOfMeasure": "1 GB/Month", "tierMinimumUnits": 0, "type": "Consumption"},
            {"meterName": "Hot LRS Write Operations", "retailPrice": 0.05, "skuName": "Hot LRS", "armRegionName": "eastus", "unitOfMeasure": "10K", "tierMinimumUnits": 0, "type": "Consumption"},
            {"meterName": "Hot Read Operations", "retailPrice": 0.004, "skuName": "Hot LRS", "armRegionName": "eastus", "unitOfMeasure": "10K", "tierMinimumUnits": 0, "type": "Consumption"},
        ]
    # Azure OpenAI gpt-4o (classic "Azure OpenAI" product)
    if has("productName eq 'Azure OpenAI'", "armRegionName eq 'eastus'") and "GPT5" not in f and "Reasoning" not in f and "Embedding" not in f:
        return [
            {"meterName": "gpt-4o inp Gl", "retailPrice": 2.5, "skuName": "gpt-4o", "armRegionName": "eastus", "unitOfMeasure": "1M Tokens", "tierMinimumUnits": 0, "type": "Consumption"},
            {"meterName": "gpt-4o opt Gl", "retailPrice": 10.0, "skuName": "gpt-4o", "armRegionName": "eastus", "unitOfMeasure": "1M Tokens", "tierMinimumUnits": 0, "type": "Consumption"},
        ]
    # App Service Plan Standard S1
    if has("Azure App Service Standard Plan'", "eastus"):
        return [{"meterName": "S1 App Service", "retailPrice": 0.10, "skuName": "S1", "armRegionName": "eastus", "unitOfMeasure": "1 Hour", "tierMinimumUnits": 0, "type": "Consumption"}]
    # App Service Plan Premium v3 Linux P1v3
    if has("Azure App Service Premium v3 Plan - Linux"):
        return [{"meterName": "P1 v3 App - Linux", "retailPrice": 0.28, "skuName": "P1 v3", "armRegionName": "eastus", "unitOfMeasure": "1 Hour", "tierMinimumUnits": 0, "type": "Consumption"}]
    # Functions Consumption (Standard Execution Time + Standard Total Executions)
    if has("serviceName eq 'Functions'", "productName eq 'Functions'"):
        return [
            {"meterName": "Standard Execution Time", "retailPrice": 1.6e-05, "skuName": "Standard", "armRegionName": "eastus", "unitOfMeasure": "1 GB Second", "tierMinimumUnits": 400000, "type": "Consumption"},
            {"meterName": "Standard Total Executions", "retailPrice": 2e-06, "skuName": "Standard", "armRegionName": "eastus", "unitOfMeasure": "10", "tierMinimumUnits": 1000000, "type": "Consumption"},
        ]
    # Static Web Apps Standard, centralindia -- deliberately empty (real gap this PoC confirmed live)
    if has("productName eq 'Static Web Apps'", "armRegionName eq 'centralindia'"):
        return []
    # Static Web Apps Standard, eastus2 fallback -- tier + bandwidth in one shared filter
    if has("productName eq 'Static Web Apps'", "armRegionName eq 'eastus2'", "skuName eq 'Standard'"):
        return [
            {"meterName": "Standard App", "retailPrice": 9.0, "skuName": "Standard", "armRegionName": "eastus2", "unitOfMeasure": "1/Month", "tierMinimumUnits": 0, "type": "Consumption"},
            {"meterName": "Standard Bandwidth Usage", "retailPrice": 0.0, "skuName": "Standard", "armRegionName": "eastus2", "unitOfMeasure": "1 GB", "tierMinimumUnits": 0, "type": "Consumption"},
            {"meterName": "Standard Bandwidth Usage", "retailPrice": 0.2, "skuName": "Standard", "armRegionName": "eastus2", "unitOfMeasure": "1 GB", "tierMinimumUnits": 100, "type": "Consumption"},
        ]
    # Log Analytics PAYG ingestion
    if has("serviceName eq 'Log Analytics'", "skuName eq 'Standard'"):
        return [{"meterName": "Standard Data Analyzed", "retailPrice": 2.30, "skuName": "Standard", "armRegionName": "eastus", "unitOfMeasure": "1 GB", "tierMinimumUnits": 0, "type": "Consumption"}]
    # Virtual Machines (standalone + AKS node-pool VMSS instances, same billing model): Standard_F8, Linux
    # AND Windows variants, plus Spot/Cloud-Services rows that must be excluded by is_candidate() -- this
    # exercises the SAME filtering logic a live run relies on, not a pre-filtered fixture.
    if has("armSkuName eq 'Standard_F8'"):
        return [
            {"productName": "Virtual Machines F Series", "meterName": "F8", "retailPrice": 0.376, "skuName": "Standard_F8", "armRegionName": "eastus", "unitOfMeasure": "1 Hour", "tierMinimumUnits": 0, "type": "Consumption"},
            {"productName": "Virtual Machines F Series Windows", "meterName": "F8", "retailPrice": 0.556, "skuName": "Standard_F8", "armRegionName": "eastus", "unitOfMeasure": "1 Hour", "tierMinimumUnits": 0, "type": "Consumption"},
            {"productName": "Virtual Machines F Series", "meterName": "F8 Spot", "retailPrice": 0.0752, "skuName": "Standard_F8 Spot", "armRegionName": "eastus", "unitOfMeasure": "1 Hour", "tierMinimumUnits": 0, "type": "Consumption"},
            {"productName": "Cloud Services F Series", "meterName": "F8", "retailPrice": 0.376, "skuName": "Standard_F8", "armRegionName": "eastus", "unitOfMeasure": "1 Hour", "tierMinimumUnits": 0, "type": "Consumption"},
        ]
    # Standard_E8ds_v5, Linux only (used for the AKS node-pool VM mock line)
    if has("armSkuName eq 'Standard_E8ds_v5'"):
        return [{"productName": "Virtual Machines Edsv5 Series", "meterName": "E8ds v5", "retailPrice": 0.714, "skuName": "Standard_E8ds_v5", "armRegionName": "eastus", "unitOfMeasure": "1 Hour", "tierMinimumUnits": 0, "type": "Consumption"}]
    # Standard_F4 -- deliberately NO match (demonstrates the real "no rate found" UNAVAILABLE path for VMs)
    if has("armSkuName eq 'Standard_F4'"):
        return []
    # AKS control-plane Standard tier (+ the Premium/LTS add-on meter, priced but not live-verified together)
    if has("serviceName eq 'Azure Kubernetes Service'", "productName eq 'Azure Kubernetes Service'"):
        return [
            {"productName": "Azure Kubernetes Service", "meterName": "Standard Uptime SLA", "retailPrice": 0.10, "skuName": "Standard", "armRegionName": "eastus", "unitOfMeasure": "1 Hour", "tierMinimumUnits": 0, "type": "Consumption"},
            {"productName": "Azure Kubernetes Service", "meterName": "Standard Long Term Support", "retailPrice": 0.60, "skuName": "Standard", "armRegionName": "eastus", "unitOfMeasure": "1 Hour", "tierMinimumUnits": 0, "type": "Consumption"},
        ]
    # Azure Container Apps Consumption plan -- Active vCPU/Memory usage rates
    if has("serviceName eq 'Azure Container Apps'"):
        return [
            {"productName": "Azure Container Apps", "meterName": "Standard vCPU Active Usage", "retailPrice": 2.4e-05, "skuName": "Standard", "armRegionName": "eastus", "unitOfMeasure": "1 Second", "tierMinimumUnits": 0, "type": "Consumption"},
            {"productName": "Azure Container Apps", "meterName": "Standard Memory Active Usage", "retailPrice": 3e-06, "skuName": "Standard", "armRegionName": "eastus", "unitOfMeasure": "1 GiB Second", "tierMinimumUnits": 0, "type": "Consumption"},
        ]
    return []  # anything not recognized -- a genuine "no rate found", exercising the real UNAVAILABLE path too


def build_mock_report(period: str, subscription_id: str) -> UsageCostReport:
    period_start, period_end = month_bounds(period)
    retail = RetailPriceCache(mock=True)
    lines: list[UsageCostLine] = []

    # --- Redis: one COMPUTED (createdAt known), one ASSUMED (createdAt unknown), one price-UNAVAILABLE ---
    lines.append(calc_redis_line(
        RawRedisResource(resource_id="/x/redis1", name="sonic-redis-cache", resource_group="sonic", resource_type=RT_REDIS,
                         location="eastus", sku_name="Basic", sku_family="C", sku_capacity=1,
                         created_at=datetime(2026, 6, 1, tzinfo=timezone.utc)),
        retail, period_start, period_end,
    ))
    lines.append(calc_redis_line(
        RawRedisResource(resource_id="/x/redis2", name="sonic-redis-enterprise", resource_group="sonic", resource_type=RT_REDIS_ENTERPRISE,
                         location="eastus", sku_name="Enterprise_E10", created_at=None),
        retail, period_start, period_end,
    ))
    lines.append(calc_redis_line(
        RawRedisResource(resource_id="/x/redis3", name="sonic-redis-isolated", resource_group="sonic", resource_type=RT_REDIS,
                         location="eastus", sku_name="Isolated", sku_family="P", sku_capacity=1,
                         created_at=datetime(2026, 5, 1, tzinfo=timezone.utc)),
        retail, period_start, period_end,
    ))

    # --- PostgreSQL: storage COMPUTED, compute ASSUMED (Activity Log query failed; the mock Retail
    # Prices fixture below matches the exact 4-vCore size, so the generic-per-vCore-fallback ->
    # APPROXIMATE path isn't exercised by --mock -- see _postgres_compute_hourly_rate for that path) ---
    lines.extend(calc_postgres_lines(
        RawPostgresServer(resource_id="/x/pg1", name="proddashboarddatabase", resource_group="sonicdashboard-prod",
                          location="eastus", sku_name="Standard_D4ds_v4",
                          created_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                          storage_avg_bytes=50 * 1024 ** 3, activity_log_events=None),
        retail, period_start, period_end,
    ))

    # --- Storage account: capacity COMPUTED, transactions APPROXIMATE (incl. one measured-zero) ---
    lines.extend(calc_storage_account_lines(
        RawStorageAccount(resource_id="/x/sa1", name="sonicdashboardprodsa", resource_group="sonicdashboard-prod",
                          location="eastus", sku_name="Standard_LRS", access_tier="Hot",
                          capacity_by_tier={"Hot": 200 * 1024 ** 3},
                          transactions_by_kind={"read": 500_000.0, "write": 0.0}),
        retail, period_start, period_end,
    ))

    # --- Azure OpenAI / Foundry: sonic-agent (both classic AND Agents paths checked, both genuinely zero
    # -> COMPUTED $0.00, fixed 2026-07-20 -- this used to render UNAVAILABLE "Agents API gap" before this PoC
    # knew how to query the project sub-resource at all); a classic account with real usage (COMPUTED); an
    # account with REAL Agents-API usage (COMPUTED, exercises the new pricing path end-to-end since live
    # usage was confirmed zero in the period this was tested against); and an account where the Agents check
    # itself couldn't run (UNAVAILABLE, KNOWN GAP -- distinct from a confirmed zero) ---
    lines.extend(calc_openai_lines(
        RawOpenAIAccount(resource_id="/x/aoai1", name="sonic-agent", resource_group="sonic", location="eastus",
                         tokens_by_deployment={}, agent_tokens_by_project={"Sonic Agent": {}}),
        retail, period_start, period_end,
    ))
    lines.extend(calc_openai_lines(
        RawOpenAIAccount(resource_id="/x/aoai2", name="propel-openai-classic", resource_group="sonic", location="eastus",
                         tokens_by_deployment={"gpt-4o": (2_000_000.0, 500_000.0)}, agent_tokens_by_project=None),
        retail, period_start, period_end,
    ))
    lines.extend(calc_openai_lines(
        RawOpenAIAccount(resource_id="/x/aoai3", name="propel-agent-active", resource_group="sonic", location="eastus",
                         tokens_by_deployment={}, agent_tokens_by_project={"agent-project": {"gpt-4o": (150_000.0, 40_000.0)}}),
        retail, period_start, period_end,
    ))
    lines.extend(calc_openai_lines(
        RawOpenAIAccount(resource_id="/x/aoai4", name="old-style-openai", resource_group="sonic", location="eastus",
                         tokens_by_deployment={}, agent_tokens_by_project=None),
        retail, period_start, period_end,
    ))

    # --- App Service Plans: one COMPUTED, one ASSUMED (Linux, no createdAt) ---
    lines.append(calc_app_service_plan_line(
        RawAppServicePlan(resource_id="/x/asp1", name="ASP-sonic-query-runner", resource_group="queryrunnerreportsprod",
                          location="eastus", sku_name="S1", sku_tier="Standard", capacity=1, is_linux=False,
                          created_at=datetime(2026, 3, 15, tzinfo=timezone.utc)),
        retail, period_start, period_end,
    ))
    lines.append(calc_app_service_plan_line(
        RawAppServicePlan(resource_id="/x/asp2", name="ASP-sonic-web", resource_group="sonic",
                          location="eastus", sku_name="P1v3", sku_tier="PremiumV3", capacity=2, is_linux=True,
                          created_at=None),
        retail, period_start, period_end,
    ))

    # --- Function Apps: Linux Consumption UNAVAILABLE, Windows Consumption APPROXIMATE
    # (monthly free grant not modeled -- see calc_function_app_lines) ---
    lines.extend(calc_function_app_lines(
        RawFunctionApp(resource_id="/x/func1", name="sonicdashboard-prod-sonic-func", resource_group="sonicdashboard-prod",
                       location="eastus", is_linux=True),
        retail, period_start, period_end,
    ))
    lines.extend(calc_function_app_lines(
        RawFunctionApp(resource_id="/x/func2", name="query-runner-reports-prod", resource_group="queryrunnerreportsprod",
                       location="eastus", is_linux=False, execution_count=1_500_000.0, execution_units_mb_ms=800_000_000.0),
        retail, period_start, period_end,
    ))

    # --- Static Web Apps: Free COMPUTED $0, Standard in centralindia (fallback-region COMPUTED + bandwidth APPROXIMATE) ---
    lines.extend(calc_static_web_app_lines(
        RawStaticWebApp(resource_id="/x/swa1", name="sonic-docs", resource_group="sonic", location="eastus", sku_tier="Free", bytes_sent=1_000_000.0),
        retail, period_start, period_end,
    ))
    lines.extend(calc_static_web_app_lines(
        RawStaticWebApp(resource_id="/x/swa2", name="sonic-portal", resource_group="sonic", location="centralindia", sku_tier="Standard",
                        bytes_sent=5 * 1024 ** 3),
        retail, period_start, period_end,
    ))

    # --- Log Analytics: one COMPUTED, one UNAVAILABLE (query failed) ---
    lines.append(calc_log_analytics_line(
        RawLogAnalyticsWorkspace(resource_id="/x/la1", name="sonicdashboard-prod-la", resource_group="sonicdashboard-prod",
                                 location="eastus", workspace_customer_id="mock-workspace-1", billable_gb=45.2, query_error=None),
        retail, period_start, period_end,
    ))
    lines.append(calc_log_analytics_line(
        RawLogAnalyticsWorkspace(resource_id="/x/la2", name="propel-analytics-la", resource_group="propel-analytics",
                                 location="eastus", workspace_customer_id="mock-workspace-2", billable_gb=None,
                                 query_error="HTTPError: 403 Forbidden (mock -- simulates a permissions/scope gap)"),
        retail, period_start, period_end,
    ))

    # --- Standalone Virtual Machines: COMPUTED (real reconciled hours from a deallocate+start pair),
    # ASSUMED (query succeeded, zero events, confirmed within retention), ASSUMED (query succeeded, zero
    # events, but period predates the 90-day retention window), ASSUMED (Activity Log query itself failed --
    # also a Windows VM, to exercise the Windows Retail Prices product-name path), and UNAVAILABLE (VM size
    # not in this PoC's mock Retail Prices fixture) ---
    lines.append(calc_vm_line(
        RawVirtualMachine(resource_id="/x/vm1", name="clickhouse-prod-vm", resource_group="clickhouse-prod",
                          resource_type=RT_VM, category_label="Virtual Machine", location="eastus", vm_size="Standard_F8",
                          os_type="Linux",
                          activity_log_events=[
                              {"eventTimestamp": "2026-06-10T08:00:00Z", "operationName": {"value": "Microsoft.Compute/virtualMachines/deallocate/action"}},
                              {"eventTimestamp": "2026-06-12T08:00:00Z", "operationName": {"value": "Microsoft.Compute/virtualMachines/start/action"}},
                          ],
                          activity_log_outside_retention=False),
        retail, period_start, period_end,
    ))
    lines.append(calc_vm_line(
        RawVirtualMachine(resource_id="/x/vm2", name="test-multi-emulators", resource_group="propel-context-engine",
                          resource_type=RT_VM, category_label="Virtual Machine", location="eastus", vm_size="Standard_F8",
                          os_type="Linux", activity_log_events=[], activity_log_outside_retention=False),
        retail, period_start, period_end,
    ))
    lines.append(calc_vm_line(
        RawVirtualMachine(resource_id="/x/vm3", name="web-crawler", resource_group="propel-context-engine",
                          resource_type=RT_VM, category_label="Virtual Machine", location="eastus", vm_size="Standard_F8",
                          os_type="Linux", activity_log_events=[], activity_log_outside_retention=True),
        retail, period_start, period_end,
    ))
    lines.append(calc_vm_line(
        RawVirtualMachine(resource_id="/x/vm4", name="legacy-winapp-vm", resource_group="sonic",
                          resource_type=RT_VM, category_label="Virtual Machine", location="eastus", vm_size="Standard_F8",
                          os_type="Windows", activity_log_events=None, activity_log_outside_retention=False),
        retail, period_start, period_end,
    ))
    lines.append(calc_vm_line(
        RawVirtualMachine(resource_id="/x/vm5", name="unrecognized-sku-vm", resource_group="sonic",
                          resource_type=RT_VM, category_label="Virtual Machine", location="eastus", vm_size="Standard_F4",
                          os_type="Linux", activity_log_events=[], activity_log_outside_retention=False),
        retail, period_start, period_end,
    ))

    # --- AKS node-pool VMs: same calc_vm_line as standalone VMs, just a different category_label/resource_type
    # so the report shows which cluster/pool it came from ---
    lines.append(calc_vm_line(
        RawVirtualMachine(resource_id="/x/vmss1", name="aks-agentpool-vmss_0",
                          resource_group="MC_airbyte_airbyte-cluster-2_eastus", resource_type=RT_VMSS_VM,
                          category_label="AKS node pool VM (airbyte-cluster-2/aks-agentpool-vmss)", location="eastus",
                          vm_size="Standard_E8ds_v5", os_type="Linux", activity_log_events=[], activity_log_outside_retention=False),
        retail, period_start, period_end,
    ))

    # --- AKS control plane: one Free tier (COMPUTED $0, no charge), one Standard tier (ASSUMED -- no
    # systemData.createdAt, matching this file's existing no-createdAt pattern) ---
    lines.append(calc_aks_control_plane_line(
        RawAksCluster(resource_id="/x/aks1", name="airbyte-cluster-2", resource_group="airbyte", location="eastus",
                      sku_tier="Free", node_resource_group="MC_airbyte_airbyte-cluster-2_eastus", created_at=None),
        retail, period_start, period_end,
    ))
    lines.append(calc_aks_control_plane_line(
        RawAksCluster(resource_id="/x/aks2", name="n8n-cluster-standard-example", resource_group="n8n", location="eastus",
                      sku_tier="Standard", node_resource_group="MC_n8n_n8n-cluster-standard-example_eastus", created_at=None),
        retail, period_start, period_end,
    ))

    # --- Container Apps: APPROXIMATE (real avg-replica-count x configured cpu/memory, priced at the
    # Active-usage rate as an upper bound -- see calc_container_app_lines for exactly why) ---
    lines.extend(calc_container_app_lines(
        RawContainerApp(resource_id="/x/ca1", name="propel-langfuseprod-lf-web", resource_group="propel-langfuseprod",
                        location="eastus", total_cpu_per_replica=1.0, total_memory_gib_per_replica=2.0, avg_replicas=1.2),
        retail, period_start, period_end,
    ))

    # --- Azure Databricks: UNAVAILABLE, missing env vars -- forced via env={} so this never depends on (or
    # risks a real network call from) whatever the operator's actual shell environment happens to have set ---
    lines.append(fetch_databricks_dbu_usage(period_start, period_end, env={}))

    return UsageCostReport(
        subscription_id=subscription_id, period=period,
        period_start=_iso(period_start), period_end=_iso(period_end),
        mock=True, lines=lines,
    )


# --------------------------------------------------------------------------
# Live report -- discovers resources subscription-wide (or within
# AZURE_RESOURCE_GROUP_FILTER / --resource-group, if given), fetches each
# one's real ARM/Monitor data, and runs it through the exact same calc_*
# functions the mock report uses.
# --------------------------------------------------------------------------

# Bounded worker pool for the concurrent per-resource fetch+calc work in `build_live_report`
# below (2026-07-21 perf fix). These are I/O-bound network calls (Azure Monitor metrics, ARM
# GETs, the Retail Prices API), not CPU-bound work, so Python's GIL is not a blocker to real
# wall-clock speedup via threads. 16 is a conservative, explicit bound (not unbounded
# parallelism): ARM/Monitor/Retail enforce per-subscription/per-tenant rate limits, and this
# script has no retry/backoff for a 429 today (see the DEVIATION note in _run_resource_tasks for
# why that pre-existing gap is not newly solved here) -- a large burst of simultaneous requests
# would make a 429 more likely to actually occur, not just theoretically possible. 16 concurrent
# in-flight requests against ARM/Monitor is comfortably inside documented ARM throttling limits
# (typically hundreds of requests/min per subscription) while still giving a large speedup over
# the fully sequential one-resource-at-a-time original. Re-tune with real throttling evidence,
# not by guessing higher.
AZURE_FETCH_MAX_WORKERS = 16


def _run_resource_tasks(tasks: list[Callable[[], list["UsageCostLine"]]], max_workers: int) -> list["UsageCostLine"]:
    """Runs `tasks` (each a zero-arg callable returning `list[UsageCostLine]`) using a bounded
    pool of plain `threading.Thread(daemon=True)` workers pulling from a shared `queue.Queue`.

    DEVIATION HISTORY (2026-07-21, SECOND pass at this fix -- the first pass was a real,
    QA-reproduced regression, not theoretical): the first version of this concurrency change
    used `concurrent.futures.ThreadPoolExecutor`. That was wrong. `ThreadPoolExecutor` worker
    threads are deliberately created as NON-daemon threads, and the `concurrent.futures.thread`
    module registers a PROCESS-WIDE `atexit` hook (`_python_exit()`) the first time ANY executor
    is constructed anywhere in the process; that hook unconditionally joins EVERY worker thread
    any `ThreadPoolExecutor` in the whole process has ever spawned before the interpreter is
    allowed to exit -- no timeout, no opt-out, no per-executor scoping. That reintroduced, one
    call-frame deeper, exactly the process-hang hazard `app/compute/azure_infra_cost.py`'s own
    `AZURE_BUILD_TIMEOUT_SECONDS` guard was built to avoid -- that guard already uses a bare
    `threading.Thread(daemon=True)` (not `ThreadPoolExecutor`) for precisely this reason (see
    that module's own DEVIATION note). Concretely reproduced: with a genuinely-stuck fetch call
    (a real network stall, not just a slow one) and `AZURE_BUILD_TIMEOUT_SECONDS` set low,
    `AzureInfraCostSource.build()` correctly raised `AzureReportError` on schedule (the outer
    guard's own daemon thread is abandoned, as designed) -- but the ENTIRE PROCESS then refused
    to exit until the stuck task eventually finished (with a short synthetic stall: exit
    ~2s late; with a very long one: the process did not exit on its own at all, only killed by
    an external `timeout`). Plain `threading.Thread` registers NO such atexit hook -- a daemon
    thread still running when the process wants to exit is simply abandoned, exactly like
    `AzureInfraCostSource.build()`'s own outer guard thread already is today. Using raw daemon
    threads here restores that exact, already-accepted risk profile (one or more abandoned
    background threads on a genuine hang, never a process-wide block) while keeping the same
    bounded, shared-pool concurrency design and the same submission-order result reassembly.

    Per-resource failure isolation, unchanged from the sequential version and unchanged again by
    this second pass: an exception from any one task is captured on its worker thread and
    re-raised here, on the calling thread, in TASK-SUBMISSION order (the first-in-order failing
    task's exception wins, mirroring `concurrent.futures.Future.result()`'s own semantics) --
    still fails the whole call exactly as an uncaught exception would have sequentially. This is
    a genuine PRE-EXISTING gap in this script (no per-resource try/except around a fetch_*/calc_*
    pair, no 429/throttling-specific handling either -- confirmed zero matches for
    "429"/"retry"/"backoff"/"Retry-After" anywhere in this file), not something newly introduced
    or newly fixed by either pass of this concurrency change.
    """
    n = len(tasks)
    if n == 0:
        return []

    results: list[Optional[list["UsageCostLine"]]] = [None] * n
    errors: list[Optional[BaseException]] = [None] * n
    work_q: "queue.Queue[int]" = queue.Queue()
    for i in range(n):
        work_q.put(i)

    def _worker() -> None:
        while True:
            try:
                i = work_q.get_nowait()
            except queue.Empty:
                return
            try:
                results[i] = tasks[i]()
            except BaseException as exc:  # captured per-task, re-raised on the calling thread below
                errors[i] = exc
            finally:
                work_q.task_done()

    num_workers = min(max_workers, n)
    workers = [
        threading.Thread(target=_worker, name=f"azure-fetch-worker-{i}", daemon=True)
        for i in range(num_workers)
    ]
    for w in workers:
        w.start()
    for w in workers:
        w.join()  # daemon threads -- this can only block THIS call, never the process's own exit

    for i in range(n):
        if errors[i] is not None:
            raise errors[i]

    lines: list["UsageCostLine"] = []
    for i in range(n):
        lines.extend(results[i])  # type: ignore[arg-type]  -- not None: no error was raised above
    return lines


def build_live_report(subscription_id: str, period: str, resource_groups: Optional[list[str]]) -> UsageCostReport:
    # spec 003 BC3 / plan.md C5 (DG-AZ-DAYGRAIN Option 5a): period_bounds()
    # accepts BOTH the pre-existing YYYY-MM month shape (delegates straight
    # to month_bounds, byte-for-byte unchanged) and the new YYYY-MM-DD single
    # -day shape ([day, day+1)). Every existing (month) caller is unaffected;
    # this is the sole change build_live_report itself needed for day grain --
    # every fetch_*/calc_* function below already takes period_start/
    # period_end as plain datetimes and has no month-specific math of its own.
    period_start, period_end = period_bounds(period)
    auth = AzureAuth()
    arm = ARMClient(auth.token_provider(ARM_SCOPE))
    log_client = LogAnalyticsQueryClient(auth.token_provider(LOG_ANALYTICS_SCOPE))
    retail = RetailPriceCache(mock=False)

    # --- Concurrency (2026-07-21 perf fix; see _run_resource_tasks's own DEVIATION HISTORY for a
    # SECOND, QA-caught fix within this same change -- the executor mechanism below was replaced
    # after a real process-hang regression was found and reproduced, not just refactored twice for
    # no reason) --------------------------------------------------------------------------------
    # This function used to fetch+calc every one of a subscription's ~238 resources strictly
    # sequentially (one fetch_*()+calc_*() round-trip to Azure Monitor/the Retail Prices API at
    # a time), which legitimately took several minutes wall-clock for a real subscription --
    # well past AZURE_BUILD_TIMEOUT_SECONDS in app/compute/azure_infra_cost.py. Nothing was
    # hanging or broken; it was just too slow run one-at-a-time. This is a pure execution-
    # strategy change: every resource's fetch+calc pair is independent of every OTHER
    # resource's/type's (no resource type or instance reads another's result -- confirmed while
    # writing this fix by reading every fetch_*/calc_* pair below). `tasks` collects one zero-
    # arg callable per independent unit of work (each returning `list[UsageCostLine]`, even for
    # a single-line resource) across EVERY resource type -- one FLAT, SHARED, bounded pool for
    # the whole function (not parallel-within-type-then-sequential-between-types), since there is
    # no dependency between types either. `tasks` is built in the exact same order the sequential
    # version iterated and handed to `_run_resource_tasks` (bounded `threading.Thread(daemon=True)`
    # workers, NOT `concurrent.futures.ThreadPoolExecutor` -- see that function's own DEVIATION
    # HISTORY for why), which re-assembles `lines` in that same submission order -- so the CONTENT
    # and ORDER of `lines` are unchanged from the sequential version; only the execution strategy
    # differs. (Order was also confirmed order-independent for every real consumer --
    # `app.compute.azure_infra_cost.classify_and_aggregate` sums/classifies the whole list
    # regardless of order, and no test in `tests/test_azure_infra_cost.py` or
    # `tests/test_orchestrator.py` depends on `lines` order -- but preserving order costs
    # nothing here and removes any doubt.)
    #
    # Per-resource failure isolation is UNCHANGED, not newly added: today (before this fix), an
    # uncaught exception from any one resource's fetch/calc already propagates and fails the
    # WHOLE sequential build -- there is no existing per-resource try/except around a
    # fetch_*/calc_* pair anywhere in this function, only around the two nested ARM discovery
    # calls inside the AKS block (list VMSS / list VM instances), preserved verbatim below. This
    # parallel version preserves that exact fail-loud behavior via `_run_resource_tasks`, which
    # still fails this entire call exactly as an uncaught exception would have sequentially. This
    # is a genuine PRE-EXISTING gap in the script (no per-resource isolation, no
    # 429/throttling-specific handling either -- confirmed zero matches for
    # "429"/"retry"/"backoff"/"Retry-After" anywhere in this file), not something newly
    # introduced OR newly fixed by this change; adding new per-resource isolation or 429 handling
    # would be a behavior change beyond "parallelize the existing execution", so it is
    # deliberately NOT done here. Flagged, not silently left in the dark.
    # ----------------------------------------------------------------------------------------
    tasks: list[Callable[[], list[UsageCostLine]]] = []

    for res in list_resources_by_type(arm, subscription_id, RT_REDIS, resource_groups):
        def _redis_task(res=res):
            raw = fetch_redis_classic(arm, res["id"])
            return [calc_redis_line(raw, retail, period_start, period_end)]
        tasks.append(_redis_task)

    for res in list_resources_by_type(arm, subscription_id, RT_REDIS_ENTERPRISE, resource_groups):
        def _redis_ent_task(res=res):
            raw = fetch_redis_enterprise(arm, res["id"])
            return [calc_redis_line(raw, retail, period_start, period_end)]
        tasks.append(_redis_ent_task)

    for res in list_resources_by_type(arm, subscription_id, RT_POSTGRES_FLEXIBLE, resource_groups):
        def _postgres_task(res=res):
            raw = fetch_postgres_server(arm, subscription_id, res["id"], period_start, period_end)
            return calc_postgres_lines(raw, retail, period_start, period_end)
        tasks.append(_postgres_task)

    for res in list_resources_by_type(arm, subscription_id, RT_STORAGE_ACCOUNT, resource_groups):
        def _storage_task(res=res):
            raw = fetch_storage_account(arm, res["id"], period_start, period_end)
            return calc_storage_account_lines(raw, retail, period_start, period_end)
        tasks.append(_storage_task)

    for res in list_resources_by_type(arm, subscription_id, RT_COGNITIVE_ACCOUNT, resource_groups):
        def _openai_task(res=res):
            raw = fetch_openai_account(arm, res["id"], period_start, period_end)
            return calc_openai_lines(raw, retail, period_start, period_end)
        tasks.append(_openai_task)

    for res in list_resources_by_type(arm, subscription_id, RT_SERVERFARM, resource_groups):
        def _asp_task(res=res):
            raw = fetch_app_service_plan(arm, res["id"])
            return [calc_app_service_plan_line(raw, retail, period_start, period_end)]
        tasks.append(_asp_task)

    for res in list_resources_by_type(arm, subscription_id, RT_SITE, resource_groups):
        if "functionapp" not in (res.get("kind") or "").lower():
            continue  # regular Web Apps' cost is already covered by their App Service Plan line above
        def _function_app_task(res=res):
            raw = fetch_function_app(arm, res["id"], period_start, period_end)
            return calc_function_app_lines(raw, retail, period_start, period_end)
        tasks.append(_function_app_task)

    for res in list_resources_by_type(arm, subscription_id, RT_STATIC_SITE, resource_groups):
        def _static_site_task(res=res):
            raw = fetch_static_web_app(arm, res["id"], period_start, period_end)
            return calc_static_web_app_lines(raw, retail, period_start, period_end)
        tasks.append(_static_site_task)

    for res in list_resources_by_type(arm, subscription_id, RT_LOG_ANALYTICS_WORKSPACE, resource_groups):
        def _log_analytics_task(res=res):
            raw = fetch_log_analytics_workspace(arm, log_client, res["id"], period_start, period_end)
            return [calc_log_analytics_line(raw, retail, period_start, period_end)]
        tasks.append(_log_analytics_task)

    # --- Standalone Virtual Machines ---
    for res in list_resources_by_type(arm, subscription_id, RT_VM, resource_groups):
        def _vm_task(res=res):
            vm_raw = fetch_standalone_vm(arm, subscription_id, res["id"], period_start, period_end)
            return [calc_vm_line(vm_raw, retail, period_start, period_end)]
        tasks.append(_vm_task)

    # --- AKS: control-plane tier + node-pool VMs (VMSS instances inside the cluster's MC_* node resource
    # group, which is a DIFFERENT resource group from the cluster's own -- so it's walked directly via
    # nodeResourceGroup rather than via the --resource-group filter, which wouldn't otherwise reach it).
    # One task per AKS CLUSTER, not per node-pool VM instance: a cluster's own node resource group must
    # be fetched before its VMSS/instances can even be listed -- a real intra-cluster dependency chain --
    # so that discovery and all of that cluster's instances' fetch+calc stays sequential *within* the
    # cluster's own task exactly as the sequential version ran it. Only DIFFERENT clusters (and every
    # other resource type) run concurrently with each other via the shared pool below. ---
    for res in list_resources_by_type(arm, subscription_id, RT_AKS, resource_groups):
        def _aks_task(res=res):
            out: list[UsageCostLine] = []
            aks_raw = fetch_aks_cluster(arm, res["id"])
            out.append(calc_aks_control_plane_line(aks_raw, retail, period_start, period_end))
            if not aks_raw.node_resource_group:
                return out
            try:
                vmss_list = arm.list_paginated(
                    f"/subscriptions/{subscription_id}/resourceGroups/{aks_raw.node_resource_group}"
                    f"/providers/Microsoft.Compute/virtualMachineScaleSets",
                    COMPUTE_API_VERSION,
                )
            except Exception as e:
                out.append(UsageCostLine(
                    resource_name=aks_raw.name, resource_group=aks_raw.resource_group, resource_type=RT_VMSS,
                    category=f"AKS node pool VM ({aks_raw.name}) -- discovery", method="unavailable", amount_usd=None,
                    note=f"Could not list VM Scale Sets in node resource group {aks_raw.node_resource_group!r}: {type(e).__name__}: {e}",
                ))
                return out
            for vmss in vmss_list:
                vmss_name = vmss.get("name", "(unknown)")
                try:
                    instances = arm.list_paginated(f"{vmss['id']}/virtualMachines", COMPUTE_API_VERSION)
                except Exception as e:
                    out.append(UsageCostLine(
                        resource_name=f"{aks_raw.name}/{vmss_name}", resource_group=aks_raw.resource_group, resource_type=RT_VMSS,
                        category=f"AKS node pool VM ({aks_raw.name}/{vmss_name}) -- discovery", method="unavailable", amount_usd=None,
                        note=f"Could not list VM instances in scale set {vmss_name!r}: {type(e).__name__}: {e}",
                    ))
                    continue
                for inst in instances:
                    vm_raw = fetch_vmss_instance(arm, subscription_id, inst["id"], period_start, period_end, aks_raw.name, vmss_name)
                    out.append(calc_vm_line(vm_raw, retail, period_start, period_end))
            return out
        tasks.append(_aks_task)

    # --- Container Apps ---
    for res in list_resources_by_type(arm, subscription_id, RT_CONTAINERAPP, resource_groups):
        def _container_app_task(res=res):
            ca_raw = fetch_container_app(arm, res["id"], period_start, period_end)
            return calc_container_app_lines(ca_raw, retail, period_start, period_end)
        tasks.append(_container_app_task)

    # --- Azure Databricks (build-only -- see fetch_databricks_dbu_usage). No resource discovery
    # loop (env-var driven), but folded into the same shared pool for a uniform execution
    # strategy; in practice near-instant regardless, since the "missing env var" path (the only
    # one live-tested) makes no network call at all. ---
    tasks.append(lambda: [fetch_databricks_dbu_usage(period_start, period_end)])

    lines = _run_resource_tasks(tasks, AZURE_FETCH_MAX_WORKERS)

    return UsageCostReport(
        subscription_id=subscription_id, period=period,
        period_start=_iso(period_start), period_end=_iso(period_end),
        mock=False, lines=lines,
    )


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

def render_human(report: UsageCostReport) -> str:
    tag = "  [MOCK DATA]" if report.mock else "  [LIVE]"
    out = [
        f"\nAzure resource usage & cost -- subscription {report.subscription_id} -- {report.period} "
        f"({report.period_start} to {report.period_end}){tag}",
        "=" * 100,
    ]
    if not report.lines:
        out.append("  No resources discovered in any category this PoC knows about.")
    for line in report.lines:
        out.append(line.render())
    out.append("=" * 100)

    by_method: dict[str, list[UsageCostLine]] = {}
    for l in report.lines:
        by_method.setdefault(l.method, []).append(l)
    out.append(f"  {len(report.lines)} line(s): " + ", ".join(f"{len(v)} {k}" for k, v in sorted(by_method.items())))
    out.append(f"  Known total (computed + approximate + assumed): ${report.known_total:,.2f}")
    unavailable = by_method.get("unavailable", [])
    if unavailable:
        out.append(
            f"  UNAVAILABLE (no $ figure produced -- see notes above, NOT the same as $0.00): {len(unavailable)} line(s)."
        )
    out.append("=" * 100)
    if report.mock:
        out.append("\nAll figures above are synthetic (--mock). No real Azure data was queried (zero network calls).")
    else:
        out.append("\nLive run. Cost Management is NOT used (confirmed dead for this subscription -- see module")
        out.append("docstring); every $ figure above is real usage x a live Retail Prices API rate, computed by")
        out.append("this script -- not Azure's own billing engine. Treat as an estimate, cross-check before relying on it.")
    return "\n".join(out)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main():
    load_dotenv()
    # Pre-existing bug this run surfaced (not part of this iteration's 5 additions, fixed here only
    # because it silently broke this script's own documented "leave all three blank to rely on `az
    # login` instead" behavior -- confirmed live 2026-07-20 that azure-identity's
    # DefaultAzureCredential() raises ValueError("client_id should be the id of a Microsoft Entra
    # application") as soon as AZURE_CLIENT_ID is PRESENT in the environment at all, even as an empty
    # string -- which is exactly what a `.env` file with `AZURE_CLIENT_ID=` (documented as "leave
    # blank") produces via load_dotenv()'s setdefault(). Scoped to this file only (NOT load_dotenv()
    # itself, which is intentionally kept identical to poc_org_cost_allocation.py's copy) --
    # unsets these three specific vars if blank so "blank" actually means "absent" for this script.
    for _var in ("AZURE_TENANT_ID", "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET"):
        if not os.environ.get(_var):
            os.environ.pop(_var, None)

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--period", default=None, help="YYYY-MM. Default: last calendar month relative to today.")
    parser.add_argument("--subscription-id", default=None, help="Azure subscription ID. Falls back to AZURE_SUBSCRIPTION_ID env var.")
    parser.add_argument("--mock", action="store_true", help="force synthetic data, zero network calls, ignore all env vars")
    parser.add_argument("--json", action="store_true", help="machine-readable JSON output instead of a table")
    parser.add_argument(
        "--resource-group", action="append", default=None,
        help="Limit scanning to this resource group. Repeatable. Falls back to AZURE_RESOURCE_GROUP_FILTER "
        "(comma-separated) if unset; scans the whole subscription if neither is set.",
    )
    args = parser.parse_args()

    period = args.period or default_period()
    if not PERIOD_RE.match(period):
        sys.exit(f"--period must look like YYYY-MM, got: {period!r}")

    if args.mock:
        report = build_mock_report(period, args.subscription_id or MOCK_SUBSCRIPTION_ID)
    else:
        subscription_id = args.subscription_id or os.environ.get("AZURE_SUBSCRIPTION_ID")
        if not subscription_id:
            sys.exit(
                "AZURE_SUBSCRIPTION_ID is not set and --subscription-id was not passed.\n"
                "Either set it (e.g. in a .env file -- see .env.example) or pass --subscription-id, or use "
                "--mock to run against synthetic data."
            )

        missing_deps = []
        try:
            import azure.identity  # noqa: F401
        except ImportError:
            missing_deps.append("azure-identity")
        try:
            import requests  # noqa: F401
        except ImportError:
            missing_deps.append("requests")
        if missing_deps:
            sys.exit(
                f"Live mode needs packages not installed in this environment: {', '.join(missing_deps)}.\n"
                f"Run: pip install {' '.join(missing_deps)}\n"
                f"(--mock mode needs nothing beyond the standard library.)"
            )

        resource_groups = args.resource_group
        if not resource_groups:
            env_rgs = os.environ.get("AZURE_RESOURCE_GROUP_FILTER", "").strip()
            resource_groups = [rg.strip() for rg in env_rgs.split(",") if rg.strip()] or None

        try:
            report = build_live_report(subscription_id, period, resource_groups)
        except AzureUsageError as e:
            sys.exit(f"\n{e}\n")
        except Exception as e:  # anything unforeseen (network error, bad JSON, ...) -- still not zero
            sys.exit(f"\nUnexpected failure querying Azure: {type(e).__name__}: {e}\n")

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_human(report))


if __name__ == "__main__":
    main()
