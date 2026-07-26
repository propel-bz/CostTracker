#!/usr/bin/env python3
"""
Sonic Per-Org Cost Allocation -- Proof of Concept
===================================================

Calculates one organization's share of Sonic's operating cost across the
four categories from the project brief, using exactly the formulas derived
in notes.md Section 9 / the cost-ledger artifact:

  1. AI / LLM usage    -- Direct:       Langfuse cost_usd, joined to org_id
                                          via sonic.chat_sessions.id = sessionId
  2. Infra & compute   -- storage:       Direct, exact bytes per warehouse schema
                         everything else: Shared, proxied by that same storage-bytes ratio
  3. Data pipeline     -- Shared, proxied by ingested-row-count ratio
                          (interim -- pending confirmation of Airbyte's per-client isolation)
  4. Third-party       -- Fathom / Notion: Shared, proxied by word-count ratio
                                            (flagged as an unvalidated hypothesis)
                          HubSpot:          Shared, spend-share fallback
                                            (no per-org content object exists to proxy from)

STATUS: proof of concept, not production code.

CREDENTIALS / LIVE MODE
------------------------
Reads a `.env` file in the working directory if present (no python-dotenv
dependency -- see load_dotenv() below). Real environment variables always
win over the file. Copy .env.example to .env and fill in what you have.

  SONIC_DATABASE_URL     REQUIRED for any live run. Org identity, storage,
                          pipeline volume, and the Fathom/Notion org-join
                          queries (client_meetings, client_notion) all read
                          from here. Missing this -> the script refuses to
                          run live at all and tells you to pass --mock instead.
  LANGFUSE_HOST           Optional, all three gate the AI/LLM category together.
  LANGFUSE_PUBLIC_KEY     Langfuse's public REST API (v1 Metrics API), NOT a
  LANGFUSE_SECRET_KEY     database connection -- see LangfuseSource below for
                          why direct DB access to Langfuse was confirmed wrong
                          (self-hosted v3 keeps trace/cost data in ClickHouse,
                          not Postgres, and Langfuse's own docs disclaim that
                          internal schema as an unstable, unsupported contract).
  FATHOM_API_KEY          Optional. Gates the Fathom category specifically.
  NOTION_API_KEY          Optional. Gates the Notion category specifically.

Each optional credential group is independent: with SONIC_DATABASE_URL set
but (say) FATHOM_API_KEY not yet added to your .env, every category runs
live EXCEPT Fathom, which renders as an honest `blocked` line explaining
exactly what's missing -- never a silent $0.00 that looks like a real answer.
This is deliberate (see the "silent stub" discussion this script was built
to fix): a category is either computed from real data, or it says so.

  (live mode needs `pip install psycopg2-binary requests`; --mock mode needs
  nothing beyond the standard library)

Dollar totals that Azure Cost Management currently cannot supply (see
notes.md #1 -- Cost Management is empty for this subscription) are CLI
arguments this script never invents a default for in live mode.

Usage:
  python poc_org_cost_allocation.py --org org-003 --mock

  python poc_org_cost_allocation.py --org org-003 --period 2026-06 \\
      --storage-total-usd 640.00 \\
      --shared-infra-total-usd 4200.00 \\
      --data-pipeline-total-usd 900.00 \\
      --fathom-bill-usd 96.00 \\
      --notion-bill-usd 60.00 \\
      --hubspot-bill-usd 890.00
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Optional


# --------------------------------------------------------------------------
# .env loading -- minimal, dependency-free. Real env vars always win.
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
# Data model
# --------------------------------------------------------------------------

@dataclass
class CostLine:
    category: str
    method: str  # "direct" | "shared-proxy" | "spend-share" | "blocked"
    amount_usd: Optional[float]
    proxy_metric: Optional[str] = None
    proxy_share: Optional[float] = None
    note: str = ""

    def render(self) -> str:
        amt = f"${self.amount_usd:,.2f}" if self.amount_usd is not None else "-- BLOCKED --"
        share = f"  ({self.proxy_share:.2%} of {self.proxy_metric})" if self.proxy_share is not None else ""
        header = f"  {self.category:<44} {amt:>12}  [{self.method}]{share}"
        wrapped_note = "\n".join(f"      {self.note[i:i + 96]}" for i in range(0, len(self.note), 96))
        return f"{header}\n{wrapped_note}"


# --------------------------------------------------------------------------
# Data-access layer -- one class per system. These classes are "pure live":
# a method call assumes its credential is genuinely present. The orchestration
# layer (compute_all_org_lines) is the ONLY place that decides mock vs. live
# vs. blocked -- so that decision is never duplicated or silently defaulted
# inside a data-access class.
# --------------------------------------------------------------------------

def _scalar(cur) -> Any:
    """fetchone()[0] with a type-safe guard -- an aggregate query with no
    GROUP BY always returns exactly one row, but psycopg2's stubs type
    fetchone() as Optional, so this makes that guarantee explicit instead
    of asserting it implicitly via a bare subscript."""
    row = cur.fetchone()
    assert row is not None, "aggregate query unexpectedly returned no rows"
    return row[0]


# --------------------------------------------------------------------------
# Connection safety (db-safety-auditor fix, 2026-07-24) -- this PoC predates
# worker/db/sonic.py::open_sonic_connection() (T6), the documented single
# choke point every other Sonic caller in this repo now routes through
# (sonic_source_adapters.SonicDB included). This script is a standalone CLI
# that manages its own --mock/.env/live-mode branching independently of
# worker.config's conventions, so it can't just call open_sonic_connection()
# directly without pulling that machinery in wholesale -- but every
# `psycopg2.connect()` this file opens against real Sonic credentials MUST
# still get the IDENTICAL defense-in-depth guarantees open_sonic_connection()
# gives every other caller, regardless of what the DSN's Postgres role
# itself grants:
#   1. `conn.set_session(readonly=True, autocommit=True)` immediately after
#      connecting, before any query runs -- a write fails even if the role's
#      grants were ever misconfigured.
#   2. A bounded `statement_timeout`, reusing worker.config's
#      SONIC_STATEMENT_TIMEOUT_MS / DEFAULT_STATEMENT_TIMEOUT_MS as the
#      single source of truth for that bound (not a second, independently
#      invented default) -- so a runaway read here can never hang or lock
#      Sonic prod either.
# This file previously opened two separate unenforced psycopg2.connect(dsn)
# calls against SONIC_DATABASE_URL (SonicDB.__init__ and
# resolve_session_to_org) -- both now route through this one helper.
# --------------------------------------------------------------------------

def _open_readonly_sonic_connection(dsn: str):
    import psycopg2
    from worker.config import get_statement_timeout_ms

    conn = psycopg2.connect(dsn)
    conn.set_session(readonly=True, autocommit=True)
    with conn.cursor() as cur:
        cur.execute(f"SET statement_timeout = {int(get_statement_timeout_ms())};")
    return conn


# R5 (spec.md) -- confirmed live 2026-07-18 (notes.md #16/#285): org 65
# (trypropelai, domain trypropel.ai) and org 780 (propelbz, domain
# propel.bz) are Propel's own internal/test organizations sitting in the
# same `sonic.organisation` table as real clients (active=true, so they are
# NOT already filtered out by the active-org query). R5 requires they
# receive no cost figure of their own AND that their usage never enters the
# numerator or denominator of any shared-pool ratio (storage-byte,
# row-count, word-count, spend-share). This is the single source of truth
# for that exclusion -- every org-identifying query in SonicDB applies it.
R5_EXCLUDED_ORG_IDS = {"65", "780"}


class SonicDB:
    """proddashboarddatabase -- org identity, storage bytes, pipeline volume,
    and the two org-join tables that back the Fathom/Notion proxies."""

    def __init__(self, dsn: Optional[str]):
        self._conn = None
        if dsn:
            self._conn = _open_readonly_sonic_connection(dsn)

    def get_all_orgs(self) -> list[dict]:
        """In-scope org list per R5: active orgs minus the R5 exclusion set.
        Filtered in SQL (so the exclusion is visible in the query itself)
        AND again in Python against R5_EXCLUDED_ORG_IDS (belt-and-suspenders
        so this can never silently regress if the SQL clause and the
        constant ever drift apart, and so the mock path is covered too)."""
        if self._conn:
            with self._conn.cursor() as cur:
                cur.execute(
                    "SELECT id, domain FROM sonic.organisation "
                    "WHERE active = true AND id != ALL(%s) ORDER BY id",
                    ([int(x) for x in R5_EXCLUDED_ORG_IDS],),
                )
                rows = [{"org_id": str(r[0]), "domain": r[1]} for r in cur.fetchall()]
        else:
            rows = MOCK_ORGS
        return [o for o in rows if o["org_id"] not in R5_EXCLUDED_ORG_IDS]

    def get_storage_bytes(self, schema_name: str) -> int:
        """Direct measurement: exact bytes for one client warehouse schema."""
        if self._conn:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT COALESCE(SUM(pg_total_relation_size(c.oid)), 0)
                    FROM pg_class c
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = %s AND c.relkind IN ('r', 'm')
                    """,
                    (schema_name,),
                )
                return int(_scalar(cur))
        return MOCK_STORAGE_BYTES.get(schema_name, 0)

    def get_ingested_rows(self, schema_name: str, period: str) -> int:
        """
        Proxy signal for Data Pipeline: sums the per-schema
        reporting_ingestion_runs table (deliveries + orders + attributions).
        Interim proxy pending confirmation of Airbyte's per-client isolation
        (notes.md #2).

        Confirmed live (2026-07-18): not every org's warehouse schema has
        this table -- some clients' integrations don't populate it. Unlike
        get_storage_bytes() (a parameterized pg_catalog lookup that degrades
        to 0 naturally if the schema doesn't exist), this query embeds the
        schema name directly into FROM {schema}.reporting_ingestion_runs,
        which Postgres must resolve at parse time -- a missing table there
        raises, not returns zero rows. One org's gap must not crash the
        whole report, so this is caught explicitly and degrades to 0 with a
        visible warning, the same "never silently drop, never silently
        crash" principle applied to the Fathom/Notion blocked-vs-mock fix.
        """
        if self._conn:
            import psycopg2

            try:
                with self._conn.cursor() as cur:
                    cur.execute(
                        f"""
                        SELECT COALESCE(SUM(
                            COALESCE(deliveries_pulled, 0)
                            + COALESCE(orders_pulled, 0)
                            + COALESCE(attributions_built, 0)
                        ), 0)
                        FROM {schema_name}.reporting_ingestion_runs
                        WHERE started_at >= %s AND started_at < (%s::date + interval '1 month')
                        """,
                        (period + "-01", period + "-01"),
                    )
                    return int(_scalar(cur))
            except psycopg2.errors.UndefinedTable:
                self._conn.rollback()  # required: a failed statement aborts the whole connection otherwise
                print(
                    f"  [warn] {schema_name}.reporting_ingestion_runs not found -- "
                    f"treating as 0 ingested rows for this org this period.",
                    file=sys.stderr,
                )
                return 0
        return MOCK_INGESTED_ROWS.get(schema_name, 0)

    def get_org_meeting_ids(self, period: str) -> dict[str, str]:
        """
        Fathom org join. sonic.client_meetings already carries org_id AND
        meeting_id on the same row -- no fathom_webhook_logs join needed.
        Returns {meeting_id: org_id}, R5-excluded orgs already dropped.

        R5: this feeds the Fathom word-count *shared pool* -- an excluded
        org's meetings would otherwise inflate the pool's total_words
        denominator (confirmed live 2026-07-18: org 65 has 7 client_meetings
        rows) and silently shrink every real org's share. Filtered here,
        at the join, so no caller downstream can reintroduce the leak.

        CAVEAT (unconfirmed, flagged same as warehouse_schema_for() below):
        assumes client_meetings.meeting_id is the same identifier Fathom's
        API calls recording_id. Not verified against real code -- confirm
        with engineering before trusting this in production.
        """
        if self._conn:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT meeting_id, org_id::text
                    FROM sonic.client_meetings
                    WHERE meeting_date >= %s AND meeting_date < (%s::date + interval '1 month')
                    """,
                    (period + "-01", period + "-01"),
                )
                return {
                    r[0]: r[1] for r in cur.fetchall() if r[1] not in R5_EXCLUDED_ORG_IDS
                }
        return {}

    def get_org_notion_databases(self) -> dict[str, str]:
        """Notion org join. sonic.client_notion carries org_id and
        notion_database_id directly. Returns {org_id: notion_database_id},
        R5-excluded orgs already dropped.

        R5: this feeds the Notion word-count *shared pool* -- confirmed live
        2026-07-18 that both org 65 and org 780 have a sonic.client_notion
        row, which would otherwise inflate the pool's total_words
        denominator the same way the Fathom join above would. Filtered
        here, at the join, for the same reason.
        """
        if self._conn:
            with self._conn.cursor() as cur:
                cur.execute(
                    "SELECT org_id::text, notion_database_id FROM sonic.client_notion "
                    "WHERE notion_database_id IS NOT NULL"
                )
                return {
                    r[0]: r[1] for r in cur.fetchall() if r[0] not in R5_EXCLUDED_ORG_IDS
                }
        return {}


class LangfuseSource:
    """
    Langfuse's public Metrics API (v1/legacy) -- deliberately NOT direct
    database access. An earlier version of this script ran raw SQL against
    what it assumed was Langfuse's own Postgres. Dedicated research (see
    notes.md) confirmed that was wrong on two independent counts:

      1. Wrong datastore: for a self-hosted Langfuse v3 instance (the
         current architecture), trace/observation/cost data lives in
         ClickHouse, not Postgres -- Postgres holds only config/auth data.
      2. Wrong column even if it had been Postgres: the pre-v3 legacy
         column was `calculated_total_cost`; the live ClickHouse column is
         `total_cost`.

    On top of that, Langfuse's own self-hosting docs explicitly disclaim
    the ClickHouse schema as an unstable, unsupported contract that can
    change across releases without notice, and name the public API as the
    intended compatibility surface. So the fix isn't "point the same query
    at ClickHouse instead" -- it's "stop querying the datastore directly."

    Specifically uses the *v1* (legacy) Metrics API: v2 forbids grouping by
    sessionId at all (a declared high-cardinality dimension, filter-only),
    and v2's data model is Cloud-only as of this writing -- Langfuse's own
    SDK migration guide tells self-hosted users to keep using
    `metrics_v1`/`observations_v1` for exactly this reason.
    """

    def __init__(self, host: str, public_key: str, secret_key: str):
        self.host = host.rstrip("/")
        self.auth = (public_key, secret_key)

    def cost_by_session(self, period: str) -> dict[str, float]:
        """
        Returns {sessionId: total_cost_usd} for the given YYYY-MM period via
        GET /api/public/metrics (view=traces, dimensions=[sessionId],
        metrics=[sum totalCost]) -- pre-aggregated server-side, so this is
        normally a single call, not a paginate-and-sum loop.

        No cursor exists on this endpoint, so a month with more than 1000
        distinct sessionIds can't be captured in one call (config.row_limit
        maxes out at 1000, and must always be set explicitly -- v1 emits no
        LIMIT at all if it's omitted, which is its own footgun). If the cap
        is hit, this re-queries in weekly windows and merges by sessionId.
        """
        start = date.fromisoformat(period + "-01")
        end = date(start.year + (start.month == 12), (start.month % 12) + 1, 1)

        rows = self._query_window(start, end)
        if len(rows) >= 1000:  # row_limit reached -- possible truncation, re-chunk
            rows = []
            cursor = start
            while cursor < end:
                window_end = min(cursor + timedelta(days=7), end)
                rows.extend(self._query_window(cursor, window_end))
                cursor = window_end

        merged: dict[str, float] = {}
        for r in rows:
            session_id = r.get("sessionId")
            if session_id is not None:
                merged[session_id] = merged.get(session_id, 0.0) + float(r["sum_totalCost"])
        return merged

    def _query_window(self, from_dt: date, to_dt: date) -> list[dict]:
        import requests

        query = {
            "view": "traces",
            "dimensions": [{"field": "sessionId"}],
            "metrics": [{"measure": "totalCost", "aggregation": "sum"}],
            "filters": [],
            "fromTimestamp": f"{from_dt.isoformat()}T00:00:00Z",
            "toTimestamp": f"{to_dt.isoformat()}T00:00:00Z",
            "config": {"row_limit": 1000},
        }
        resp = requests.get(
            f"{self.host}/api/public/metrics",
            params={"query": json.dumps(query)},
            auth=self.auth,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()["data"]


def resolve_session_to_org(sonic_dsn: Optional[str], session_costs: dict[str, float]) -> dict[str, float]:
    """
    The core join: trace.sessionId -> sonic.chat_sessions.id -> chat_sessions.org_id.
    Anything that doesn't resolve lands in "_unattributed", never silently dropped.
    sonic_dsn=None is the explicit mock path (used only from the pure --mock branch).

    NOTE (R5, out of scope for T8 -- flagging for T9): this join is not
    filtered against R5_EXCLUDED_ORG_IDS, so a session belonging to org 65
    or 780 resolves into org_costs["65"]/["780"] here (confirmed live
    2026-07-18: org 65 has 100 chat_sessions rows, org 780 has 5). LLM is a
    *direct*, not shared-pool, cost category, so this does not violate T8's
    AC3 (pool numerator/denominator) -- but because compute_all_org_lines
    only reads org_costs for in-scope org_ids (R5-filtered per this
    ticket), that dollar figure is read by nobody: it is correctly kept off
    org 65/780's own report (T8 AC2) and is NOT folded into "_unattributed"
    (correct, since it did resolve to a real org, just an excluded one) --
    but it is also not accounted for anywhere else. T9 (LLM compute +
    unattributed bucket) should make an explicit decision on where/whether
    to surface this figure rather than leave it an invisible gap.
    """
    if sonic_dsn:
        conn = _open_readonly_sonic_connection(sonic_dsn)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id::text, org_id::text FROM sonic.chat_sessions WHERE id::text = ANY(%s)",
                (list(session_costs.keys()),),
            )
            session_to_org = {r[0]: r[1] for r in cur.fetchall()}
    else:
        session_to_org = MOCK_SESSION_TO_ORG

    org_costs: dict[str, float] = {}
    unresolved = 0.0
    for session_id, cost in session_costs.items():
        org_id = session_to_org.get(session_id)
        if org_id:
            org_costs[org_id] = org_costs.get(org_id, 0.0) + cost
        else:
            unresolved += cost
    if unresolved:
        org_costs["_unattributed"] = unresolved
    return org_costs


class FathomSource:
    """Transcript word counts, per notes.md 6.1: GET /recordings/{id}/transcript.
    Assumes api_key is genuinely present -- callers must not construct this
    unless FATHOM_API_KEY was actually confirmed set."""

    def __init__(self, api_key: str):
        self.api_key = api_key

    def word_counts_by_meeting(self, meeting_ids: list[str]) -> dict[str, int]:
        import requests

        counts = {}
        for mid in meeting_ids:
            resp = requests.get(
                f"https://api.fathom.ai/external/v1/recordings/{mid}/transcript",
                headers={"X-Api-Key": self.api_key},
                timeout=30,
            )
            resp.raise_for_status()
            segments = resp.json()
            counts[mid] = sum(
                len(seg["text"].strip().split()) for seg in segments if seg.get("text")
            )
        return counts


class NotionSource:
    """Page/block word counts, per notes.md 6.1: recursive block-children crawl.
    Assumes api_key is genuinely present, same contract as FathomSource."""

    def __init__(self, api_key: str):
        self.api_key = api_key

    def word_count_for_database(self, database_id: str) -> int:
        import requests

        headers = {"Authorization": f"Bearer {self.api_key}", "Notion-Version": "2025-09-03"}
        ds = requests.get(
            f"https://api.notion.com/v1/databases/{database_id}", headers=headers, timeout=30
        ).json()
        data_source_id = ds["data_sources"][0]["id"]

        total_words = 0
        cursor = None
        while True:
            body = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
            page_resp = requests.post(
                f"https://api.notion.com/v1/data_sources/{data_source_id}/query",
                headers=headers,
                json=body,
                timeout=30,
            ).json()
            for page in page_resp.get("results", []):
                total_words += _crawl_page_words(page["id"], headers)
            if not page_resp.get("has_more"):
                break
            cursor = page_resp.get("next_cursor")
        return total_words


def _crawl_page_words(block_id: str, headers: dict) -> int:
    import requests

    total, cursor = 0, None
    while True:
        params = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
        resp = requests.get(
            f"https://api.notion.com/v1/blocks/{block_id}/children",
            headers=headers,
            params=params,
            timeout=30,
        ).json()
        for block in resp.get("results", []):
            total += _extract_block_words(block)
            if block.get("has_children"):
                total += _crawl_page_words(block["id"], headers)
        if not resp.get("has_more"):
            break
        cursor = resp.get("next_cursor")
    return total


def _extract_block_words(block: dict) -> int:
    btype = block.get("type")
    payload = block.get(btype, {})
    rich_text = payload.get("rich_text")
    if rich_text:
        return sum(len(rt.get("plain_text", "").split()) for rt in rich_text)
    if btype == "table_row":
        return sum(
            len(rt.get("plain_text", "").split()) for cell in payload.get("cells", []) for rt in cell
        )
    if btype == "equation":
        return len(payload.get("expression", "").split())
    return 0


# --------------------------------------------------------------------------
# Calculation layer -- implements exactly the formula cards from the artifact
# --------------------------------------------------------------------------

def calc_llm_cost(org_id: str, org_llm_costs: Optional[dict[str, float]]) -> CostLine:
    if org_llm_costs is None:
        return CostLine(
            category="AI / LLM usage",
            method="blocked",
            amount_usd=None,
            note="LANGFUSE_HOST/LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY not fully set -- can't "
            "compute LLM cost live. Set them in .env, or pass --mock.",
        )
    return CostLine(
        category="AI / LLM usage",
        method="direct",
        amount_usd=org_llm_costs.get(org_id, 0.0),
        note="SUM(langfuse.observation.cost_usd) WHERE trace.sessionId -> chat_sessions.org_id = org.",
    )


def calc_storage_cost(org_bytes: int, total_bytes: int, storage_bill_usd: Optional[float]) -> CostLine:
    if storage_bill_usd is None:
        return CostLine(
            category="Infra & compute -- storage",
            method="blocked",
            amount_usd=None,
            note="No storage bill amount provided (--storage-total-usd).",
        )
    share = (org_bytes / total_bytes) if total_bytes else 0.0
    return CostLine(
        category="Infra & compute -- storage",
        method="direct",
        amount_usd=share * storage_bill_usd,
        proxy_metric="storage bytes",
        proxy_share=share,
        note="pg_total_relation_size(org schema) / total measured bytes -- exact, no sampling.",
    )


def calc_shared_infra_cost(
    org_bytes: int, total_bytes: int, shared_infra_total_usd: Optional[float]
) -> CostLine:
    if shared_infra_total_usd is None:
        return CostLine(
            category="Infra & compute -- everything else shared",
            method="blocked",
            amount_usd=None,
            note="No $ total available -- Cost Management is empty for this subscription (notes.md #1). "
            "Pass --shared-infra-total-usd once that's fixed, or with a SKU-based manual estimate.",
        )
    share = (org_bytes / total_bytes) if total_bytes else 0.0
    return CostLine(
        category="Infra & compute -- everything else shared",
        method="shared-proxy",
        amount_usd=share * shared_infra_total_usd,
        proxy_metric="storage bytes (reused as interim proxy)",
        proxy_share=share,
        note="VM + DB compute + Function Apps + AKS + Databricks, split by the same storage-bytes ratio.",
    )


def calc_data_pipeline_cost(
    org_rows: int, total_rows: int, pipeline_total_usd: Optional[float]
) -> CostLine:
    if pipeline_total_usd is None:
        return CostLine(
            category="Data pipeline",
            method="blocked",
            amount_usd=None,
            note="No $ total available. Also pending: confirm whether Airbyte connections are isolated "
            "per client (-> direct) before trusting this row-count proxy (notes.md #2).",
        )
    share = (org_rows / total_rows) if total_rows else 0.0
    return CostLine(
        category="Data pipeline",
        method="shared-proxy",
        amount_usd=share * pipeline_total_usd,
        proxy_metric="ingested rows (reporting_ingestion_runs)",
        proxy_share=share,
        note="Interim proxy -- pending Airbyte connection-isolation confirmation (notes.md #2).",
    )


def calc_vendor_wordcount_cost(
    vendor: str,
    org_id: str,
    org_words_by_org: Optional[dict[str, int]],
    unavailable_reason: str,
    bill_usd: Optional[float],
) -> CostLine:
    """
    org_words_by_org is the key honesty mechanism here:
      - None            -> the org->content join and/or the vendor API key
                           isn't available. Renders `blocked`, distinct from
                           a legitimate zero. This is the fix for the
                           silent-stub bug: previously a missing join
                           produced an empty dict that silently computed a
                           $0.00 / 0% line indistinguishable from "this org
                           genuinely used none of it."
      - {} or a dict     -> the query genuinely ran (or mock data was used);
                           a $0.00 result here means real, measured zero usage.
    """
    if org_words_by_org is None:
        return CostLine(
            category=f"Third-party -- {vendor}",
            method="blocked",
            amount_usd=None,
            note=f"{unavailable_reason} (notes.md 6.1).",
        )
    if bill_usd is None:
        return CostLine(
            category=f"Third-party -- {vendor}",
            method="blocked",
            amount_usd=None,
            note=f"No {vendor} bill amount provided. [{unavailable_reason}]",
        )
    total_words = sum(org_words_by_org.values())
    org_words = org_words_by_org.get(org_id, 0)
    share = (org_words / total_words) if total_words else 0.0
    return CostLine(
        category=f"Third-party -- {vendor}",
        method="shared-proxy",
        amount_usd=share * bill_usd,
        proxy_metric="word count",
        proxy_share=share,
        note="UNVALIDATED HYPOTHESIS -- no industry precedent found for word count as a cost proxy "
        f"on a flat-billed tool (notes.md 6.1/6.2). Sanity-check against meeting count/duration. "
        f"[{unavailable_reason}]",
    )


def calc_hubspot_cost(
    org_allocated_so_far: float, total_allocated_so_far: float, hubspot_bill_usd: Optional[float]
) -> CostLine:
    if hubspot_bill_usd is None:
        return CostLine(
            category="Third-party -- HubSpot",
            method="blocked",
            amount_usd=None,
            note="No HubSpot bill amount provided.",
        )
    share = (org_allocated_so_far / total_allocated_so_far) if total_allocated_so_far else 0.0
    return CostLine(
        category="Third-party -- HubSpot",
        method="spend-share",
        amount_usd=share * hubspot_bill_usd,
        proxy_metric="share of already-allocated spend, across all orgs",
        proxy_share=share,
        note="No per-org content object exists for HubSpot -- falls back to spend-share, not a "
        "dedicated proxy. hubspot_deal_id is revenue data, kept out of this model entirely.",
    )


# --------------------------------------------------------------------------
# Mock data -- entirely synthetic, used only when --mock is explicitly passed
# --------------------------------------------------------------------------

MOCK_ORGS = [
    {"org_id": "org-001", "domain": "example-clinic.test"},
    {"org_id": "org-002", "domain": "example-retailer.test"},
    {"org_id": "org-003", "domain": "example-fitness.test"},
    {"org_id": "org-004", "domain": "example-media.test"},
]

MOCK_STORAGE_BYTES = {
    "org-001_wh": 149_000_000_000,
    "org-002_wh": 60_000_000_000,
    "org-003_wh": 9_000_000_000,
    "org-004_wh": 1_100_000_000,
}

MOCK_INGESTED_ROWS = {
    "org-001_wh": 480_000,
    "org-002_wh": 210_000,
    "org-003_wh": 35_000,
    "org-004_wh": 4_000,
}

MOCK_SESSION_TO_ORG = {
    "sess-a1": "org-001",
    "sess-a2": "org-001",
    "sess-b1": "org-002",
    "sess-c1": "org-003",
    "sess-c2": "org-003",
    "sess-c3": "org-003",
    "sess-d1": "org-004",
}

MOCK_LLM_COST_BY_SESSION = {
    "sess-a1": 62.10,
    "sess-a2": 18.40,
    "sess-b1": 24.75,
    "sess-c1": 5.20,
    "sess-c2": 3.10,
    "sess-c3": 1.90,
    "sess-d1": 0.65,
    "sess-unknown-1": 2.30,  # deliberately unresolved -- exercises the "_unattributed" bucket
}

MOCK_MEETING_TO_ORG = {
    "mtg-001-a": "org-001",
    "mtg-001-b": "org-001",
    "mtg-002-a": "org-002",
    "mtg-003-a": "org-003",
}
MOCK_FATHOM_WORDS_BY_MEETING = {
    "mtg-001-a": 4200,
    "mtg-001-b": 3100,
    "mtg-002-a": 1800,
    "mtg-003-a": 900,
}

MOCK_NOTION_WORDS_BY_DB = {
    "org-001_notion_db": 38_000,
    "org-002_notion_db": 12_500,
    "org-003_notion_db": 6_100,
    "org-004_notion_db": 900,
}


# --------------------------------------------------------------------------
# Per-category resolution helpers -- each returns (data_or_None, reason_string).
# This is where the None-vs-blocked-vs-mock decision actually lives, in one
# place per category, instead of being buried inside a data-access class.
# --------------------------------------------------------------------------

def _resolve_llm_costs(
    sonic_dsn: Optional[str], langfuse_creds: Optional[tuple[str, str, str]], period: str, mock: bool
) -> Optional[dict[str, float]]:
    if mock:
        return resolve_session_to_org(None, MOCK_LLM_COST_BY_SESSION)
    if not langfuse_creds:
        return None  # blocked: LANGFUSE_HOST/PUBLIC_KEY/SECRET_KEY not fully set
    host, public_key, secret_key = langfuse_creds
    langfuse = LangfuseSource(host, public_key, secret_key)
    session_costs = langfuse.cost_by_session(period)
    return resolve_session_to_org(sonic_dsn, session_costs)


def _resolve_fathom_words(
    sonic_db: SonicDB, fathom_key: Optional[str], sonic_live: bool, period: str, mock: bool
) -> tuple[Optional[dict[str, int]], str]:
    if mock:
        agg: dict[str, int] = {}
        for mid, words in MOCK_FATHOM_WORDS_BY_MEETING.items():
            oid = MOCK_MEETING_TO_ORG.get(mid)
            if oid:
                agg[oid] = agg.get(oid, 0) + words
        return agg, "mock data"
    if not sonic_live:
        return None, "SONIC_DATABASE_URL not set -- can't resolve which meetings belong to which org"
    if not fathom_key:
        return None, "FATHOM_API_KEY not set -- org->meeting mapping is known but transcripts can't be fetched"
    meeting_to_org = sonic_db.get_org_meeting_ids(period)
    if not meeting_to_org:
        return {}, "live, zero meetings this period"
    fathom = FathomSource(fathom_key)
    meeting_words = fathom.word_counts_by_meeting(list(meeting_to_org.keys()))
    agg = {}
    for mid, words in meeting_words.items():
        oid = meeting_to_org.get(mid)
        if oid:
            agg[oid] = agg.get(oid, 0) + words
    return agg, "live"


def _resolve_notion_words(
    sonic_db: SonicDB, notion_key: Optional[str], sonic_live: bool, mock: bool, org_ids: list[str]
) -> tuple[Optional[dict[str, int]], str]:
    if mock:
        return {oid: MOCK_NOTION_WORDS_BY_DB.get(f"{oid}_notion_db", 0) for oid in org_ids}, "mock data"
    if not sonic_live:
        return None, "SONIC_DATABASE_URL not set -- can't resolve which Notion database belongs to which org"
    if not notion_key:
        return None, "NOTION_API_KEY not set -- org->database mapping is known but content can't be crawled"
    org_db = sonic_db.get_org_notion_databases()
    if not org_db:
        return {}, "live, zero Notion databases configured"
    notion = NotionSource(notion_key)
    agg = {oid: notion.word_count_for_database(db_id) for oid, db_id in org_db.items()}
    return agg, "live"


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------

def warehouse_schema_for(domain: str) -> str:
    """
    org.domain -> warehouse schema name, e.g. tryeden.com -> tryedencom
    (derivation rule as observed in DATABASE_SCHEMA.md -- NOT YET CONFIRMED
    against engineering, see notes.md #5).
    """
    return re.sub(r"[^a-z0-9]", "", domain.lower())


def compute_all_org_lines(
    schemas: dict[str, str], args: argparse.Namespace, mock: bool
) -> tuple[dict[str, list[CostLine]], float]:
    """Computes the first six lines (everything but HubSpot) for every org at once --
    needed because several proxies require every org's share, not just the target's."""
    sonic_dsn = None if mock else os.environ.get("SONIC_DATABASE_URL")
    langfuse_host = None if mock else os.environ.get("LANGFUSE_HOST")
    langfuse_public_key = None if mock else os.environ.get("LANGFUSE_PUBLIC_KEY")
    langfuse_secret_key = None if mock else os.environ.get("LANGFUSE_SECRET_KEY")
    langfuse_creds = (
        (langfuse_host, langfuse_public_key, langfuse_secret_key)
        if (langfuse_host and langfuse_public_key and langfuse_secret_key)
        else None
    )
    fathom_key = None if mock else os.environ.get("FATHOM_API_KEY")
    notion_key = None if mock else os.environ.get("NOTION_API_KEY")
    sonic_live = mock or bool(sonic_dsn)  # guaranteed true in live mode by main()'s upfront check

    sonic_db = SonicDB(sonic_dsn if not mock else None)
    org_ids = list(schemas.keys())

    # --- AI / LLM ---
    org_llm_costs = _resolve_llm_costs(sonic_dsn, langfuse_creds, args.period, mock)
    unattributed_llm = (org_llm_costs or {}).get("_unattributed", 0.0)

    # --- Storage + shared infra (both keyed off the same bytes) ---
    all_bytes = {oid: sonic_db.get_storage_bytes(schemas[oid]) for oid in org_ids}
    total_bytes = sum(all_bytes.values())

    # --- Data pipeline ---
    all_rows = {oid: sonic_db.get_ingested_rows(schemas[oid], args.period) for oid in org_ids}
    total_rows = sum(all_rows.values())

    # --- Fathom / Notion (each independently live/blocked/mock) ---
    org_fathom_words, fathom_reason = _resolve_fathom_words(sonic_db, fathom_key, sonic_live, args.period, mock)
    org_notion_words, notion_reason = _resolve_notion_words(sonic_db, notion_key, sonic_live, mock, org_ids)

    result: dict[str, list[CostLine]] = {}
    for oid in org_ids:
        result[oid] = [
            calc_llm_cost(oid, org_llm_costs),
            calc_storage_cost(all_bytes[oid], total_bytes, args.storage_total_usd),
            calc_shared_infra_cost(all_bytes[oid], total_bytes, args.shared_infra_total_usd),
            calc_data_pipeline_cost(all_rows[oid], total_rows, args.data_pipeline_total_usd),
            calc_vendor_wordcount_cost(
                "Fathom", oid, org_fathom_words, fathom_reason, args.fathom_bill_usd
            ),
            calc_vendor_wordcount_cost(
                "Notion", oid, org_notion_words, notion_reason, args.notion_bill_usd
            ),
        ]
    return result, unattributed_llm


def main():
    load_dotenv()

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--org", required=True, help="org_id to report on, e.g. org-003")
    parser.add_argument("--period", default=date.today().strftime("%Y-%m"), help="YYYY-MM")
    parser.add_argument("--mock", action="store_true", help="force synthetic data, ignore all env vars")
    parser.add_argument("--storage-total-usd", type=float, default=None)
    parser.add_argument("--shared-infra-total-usd", type=float, default=None)
    parser.add_argument("--data-pipeline-total-usd", type=float, default=None)
    parser.add_argument("--fathom-bill-usd", type=float, default=None)
    parser.add_argument("--notion-bill-usd", type=float, default=None)
    parser.add_argument("--hubspot-bill-usd", type=float, default=None)
    args = parser.parse_args()

    mock = args.mock

    if not mock and not os.environ.get("SONIC_DATABASE_URL"):
        sys.exit(
            "SONIC_DATABASE_URL is not set. This is required for any live run -- org identity, "
            "storage, pipeline volume, and the Fathom/Notion org-join queries all depend on it.\n"
            "Either set it (e.g. in a .env file -- see .env.example) or pass --mock to run against "
            "synthetic data."
        )

    if not mock:
        missing_deps = []
        try:
            import psycopg2  # noqa: F401
        except ImportError:
            missing_deps.append("psycopg2-binary")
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

    # In mock mode, fill in illustrative dollar totals if the caller didn't
    # supply their own, so the script produces a full report out of the box.
    if mock:
        args.storage_total_usd = args.storage_total_usd if args.storage_total_usd is not None else 640.00
        args.shared_infra_total_usd = (
            args.shared_infra_total_usd if args.shared_infra_total_usd is not None else 4_200.00
        )
        args.data_pipeline_total_usd = (
            args.data_pipeline_total_usd if args.data_pipeline_total_usd is not None else 900.00
        )
        args.fathom_bill_usd = args.fathom_bill_usd if args.fathom_bill_usd is not None else 96.00
        args.notion_bill_usd = args.notion_bill_usd if args.notion_bill_usd is not None else 60.00
        args.hubspot_bill_usd = args.hubspot_bill_usd if args.hubspot_bill_usd is not None else 890.00

    sonic_db_probe = SonicDB(None if mock else os.environ.get("SONIC_DATABASE_URL"))
    orgs = sonic_db_probe.get_all_orgs()
    if args.org not in {o["org_id"] for o in orgs}:
        sys.exit(f"Unknown org_id: {args.org}. Known: {[o['org_id'] for o in orgs]}")

    schemas = {
        o["org_id"]: (f"{o['org_id']}_wh" if mock else warehouse_schema_for(o["domain"]))
        for o in orgs
    }

    all_org_lines, unattributed_llm = compute_all_org_lines(schemas, args, mock)

    # HubSpot's spend-share needs every org's total, not just the target's.
    total_per_org = {oid: sum(l.amount_usd or 0 for l in lines) for oid, lines in all_org_lines.items()}
    grand_total = sum(total_per_org.values())
    hubspot_line = calc_hubspot_cost(total_per_org[args.org], grand_total, args.hubspot_bill_usd)

    report = all_org_lines[args.org] + [hubspot_line]

    print(f"\nSonic per-org cost report -- {args.org} -- {args.period}" + ("  [MOCK DATA]" if mock else "  [LIVE]"))
    print("=" * 78)
    for line in report:
        print(line.render())
        print()

    known_total = sum(l.amount_usd or 0 for l in report)
    blocked = [l.category for l in report if l.amount_usd is None]
    print("-" * 78)
    print(f"  Known total (categories with a $ figure): ${known_total:,.2f}")
    if blocked:
        print(f"  BLOCKED (no $ input available):            {', '.join(blocked)}")
    if unattributed_llm:
        print(f"  Note: ${unattributed_llm:,.2f} of LLM cost this period could not be resolved")
        print(f"        to ANY org (session_id had no match in sonic.chat_sessions) -- not")
        print(f"        included above, tracked separately so it's never silently dropped.")
    print("=" * 78)
    if mock:
        print("\nAll figures above are synthetic (--mock). No real client data or dollar")
        print("figures are used unless SONIC_DATABASE_URL etc. are set and --mock is")
        print("omitted -- see the module docstring for what each env var wires up.")
    else:
        print("\nLive run. Any category above marked [blocked] means that specific")
        print("credential/input is missing -- see .env.example -- not that the value is zero.")


if __name__ == "__main__":
    main()
