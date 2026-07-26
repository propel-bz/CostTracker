#!/usr/bin/env python3
"""
Sonic Source Adapters -- Productionized (T7)
==============================================

Descends directly from the data-access layer in `poc_org_cost_allocation.py` (the
approved PoC / de facto reference implementation), per plan.md Component C2 and
Integration Points I1-I4. Traces: R2, R4, R5, R11 (spec.md).

Scope is deliberately narrow, matching T7's own framing: this module productionizes
the *source adapters* only -- `SonicDB`, `LangfuseSource`, `FathomSource`,
`NotionSource`. Every adapter here is "pure live": it assumes its credential is
genuinely present and either returns real data or raises a distinct, catchable
signal. It never silently substitutes a default/mock/zero value, and it never
decides live-vs-blocked for a cost cell -- that decision belongs to the orchestrator
(T13), not built yet, and deliberately not duplicated here (plan.md C2: "the decision
of live-vs-blocked lives only in the orchestrator, never inside an adapter").

Explicitly OUT of scope for this module (left for later tasks per plan.md/tasks.md):
  - Persisting results, computing shares/pools, or turning a raised signal into a
    Blocked cost_fact row (T9-T13).
  - Deciding whether to run live or against mock data -- that CLI-convenience
    branch stays in poc_org_cost_allocation.py; production adapters here always
    require a genuine credential (see MissingCredentialError below).

R5 ORG-LIST EXCLUSION -- SPLIT BETWEEN THIS MODULE AND C1
------------------------------------------------------------------------------
plan.md Component C2 defines this adapter's org-list read as "in-scope org list
(`sonic.organisation WHERE active` minus the R5 exclusions)" and plan.md's own
traceability table assigns R5 as "C2 org filter + C3 pool numerator/denominator
exclusion" -- i.e. plan.md splits R5 across two components: the org-*list* filter
lives here (C2/T7), the pool-*math* exclusion (ensuring the excluded orgs' usage
never enters a shared-pool numerator/denominator even via a path that doesn't go
through get_all_orgs, e.g. a stray client_meetings/client_notion row) is C1/C3's
job. This was previously implemented as entirely C1's (then T8's) responsibility,
which qa-engineer correctly flagged as contradicting plan.md's literal C2 text;
`get_all_orgs` below now applies the R5 exclusion itself. C1 (tasks.md) still has
real, non-redundant work: verifying the exclusion holds end-to-end into
`cost_fact`/`unattributed_llm`/API responses and into the shared-pool ratio math
(C1 ACs 2-3).

R5 EXCLUSION IS DOMAIN-BASED, NOT ID-BASED (ADR-0027, accepted -- correction
applied by C1)
------------------------------------------------------------------------------
An earlier revision of `get_all_orgs` below (and of `app/compute/org_scope.py`)
excluded org 65/780 by hardcoded numeric `sonic.organisation.id`. ADR-0027 found
that filter matches ZERO rows against the dev-host Sonic instance -- `trypropelai`
is `org_id=4` there, not `65` -- because org IDs are Postgres-serial values
independently assigned per database instance and do not carry over between the
dev and production Sonic connections (notes.md #11 confirmed 65/780 specifically
against production; they were never claimed to hold anywhere else). The
correction: match by `sonic.organisation.domain` ("trypropelai", "propelbz") --
resolved against the live connection at query time -- which is correct regardless
of which numeric ID either org happens to have in whichever environment this code
runs against. See `R5_EXCLUDED_DOMAINS` below.

F4 AC4 / RK7 -- per-period vendor word-count cache (this revision)
------------------------------------------------------------------------------
`FathomSource.word_counts_by_meeting` and `NotionSource.word_count_for_database`
now accept an optional `period` (YYYY-MM). When passed, results are served from
(and written back to) a `(vendor, key, period)`-keyed cache -- `FileVendorWordcountCache`
by default (on-disk JSON, survives a worker restart between scheduled sweeps) or an
injected `InMemoryVendorWordcountCache` / test double via `cache=`. `period=None`
(the default) preserves the prior always-live, uncached behaviour, so this is
backward compatible with any existing caller. This is the F4 AC4 mitigation for RK7
(Notion full crawl ~2.5-3.5h) and a precondition for ADR-0021/0023's trailing-window
sweep (C13) -- see the cache classes' own docstrings below for the full rationale.
**Known gap, flagged for the C5 ticket:** `app/compute/vendor_saas.py`'s
`resolve_fathom_words`/`resolve_notion_words` do not yet pass `period` through to
these calls, so the cache exists and is fully exercised at the adapter level but is
not yet ENGAGED end-to-end via the current vendor_saas.py call sites -- wiring that
pass-through is C5's job (out of F4's scope; C5 depends on F4), not silently done
here to avoid touching C5's not-yet-built compute/test surface.

T6 INTEGRATION -- Sonic connection acquisition delegates to worker.db.sonic
------------------------------------------------------------------------------
Earlier revisions of this module opened their own `psycopg2.connect()` against a
DSN passed directly to `SonicDB.__init__`, applying read-only + statement_timeout
via libpq `options=` (a stand-in, written when no T6 artifact existed yet in this
repository). `worker/db/sonic.py` (T6) now exists and is the documented single
choke point for Sonic prod connections ("every future caller (T7's source
adapters) must go through sonic_connection() / open_sonic_connection() rather than
opening its own psycopg2.connect()"). `SonicDB` has been rebuilt on top of it:
by default it calls `worker.db.sonic.open_sonic_connection()`, which resolves
`SONIC_DATABASE_REPLICA_URL` in preference to `SONIC_DATABASE_URL` (T6 AC3),
applies `conn.set_session(readonly=True)` plus a bounded `statement_timeout` (T6
AC1), and loads both exclusively from env/.env (T6 AC2). An already-open DB-API
connection can still be injected via `SonicDB(conn=...)` -- this is the seam unit
tests use (a mock connection), not a second production connection path.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional


# --------------------------------------------------------------------------
# Distinct signals -- the core of AC2 and AC4. Both exist because a caller
# must be able to tell "genuinely measured and it's zero/empty" apart from
# "couldn't be measured at all" -- collapsing the two into a bare 0 / {} is
# exactly the silent-$0.00 bug this whole project exists to kill, one layer
# down in the adapters instead of in the UI.
# --------------------------------------------------------------------------

class IngestionTableAbsent(Exception):
    """Raised by SonicDB.get_ingested_rows when <schema>.reporting_ingestion_runs
    does not exist for the given warehouse schema. Distinct from a legitimate
    zero-rows measurement (T7 AC2): the caller (future orchestrator, T11) must be
    able to block that org's data-pipeline cell for the period instead of folding
    a missing table into 0 rows, which would corrupt the pipeline pool's
    denominator (RK2/RK3) exactly like the PoC's original silent-$0 bug.
    """

    def __init__(self, schema_name: str):
        self.schema_name = schema_name
        super().__init__(
            f"{schema_name}.reporting_ingestion_runs does not exist -- table "
            f"absent, not a legitimate zero-row measurement."
        )


class MissingCredentialError(Exception):
    """Raised at adapter construction time when a required credential is empty
    or missing. Adapters are "pure live" (plan.md C2): a caller must never be
    able to construct one with a missing credential and have it silently
    proceed to produce an empty dict/zero result -- see T7 AC4 and
    `calc_vendor_wordcount_cost`'s docstring in poc_org_cost_allocation.py for
    the original bug this guards against.
    """


def _scalar(cur) -> Any:
    """fetchone()[0] with a type-safe guard -- an aggregate query with no
    GROUP BY always returns exactly one row, but psycopg2's stubs type
    fetchone() as Optional, so this makes that guarantee explicit instead of
    asserting it implicitly via a bare subscript. Carried over from the PoC
    unchanged."""
    row = cur.fetchone()
    assert row is not None, "aggregate query unexpectedly returned no rows"
    return row[0]


# --------------------------------------------------------------------------
# SonicDB -- proddashboarddatabase, read-only. Pure live: a genuine Sonic DSN
# (via worker.db.sonic / worker.config) or an injected connection is
# required. Unlike the PoC's SonicDB (which had a built-in mock-data fallback
# when dsn was None), this production adapter does not branch on mock-vs-live
# internally -- that inconsistency in the PoC (SonicDB had a fallback;
# FathomSource/NotionSource never did) is corrected here so every adapter
# follows the same "pure live" contract plan.md C2 describes. Mock-mode CLI
# convenience stays in poc_org_cost_allocation.py.
# --------------------------------------------------------------------------

# R5 (spec.md): orgs with domain "trypropelai" and "propelbz" are excluded from
# all cost computation and from every shared-pool numerator/denominator.
# plan.md C2 assigns the org-*list* half of that exclusion to this adapter's
# get_all_orgs (see the module docstring's "R5 ORG-LIST EXCLUSION" section);
# C1/C3 owns the pool-math half.
#
# ADR-0027 (accepted): matched by DOMAIN, never a hardcoded numeric org_id --
# a numeric ID (the original 65/780) is a Postgres-serial value specific to one
# database instance and does not carry over to a different Sonic connection
# (confirmed: it matches zero rows on the dev host, where trypropelai is
# org_id=4). Domain is the stable, environment-portable identifier.
R5_EXCLUDED_DOMAINS: frozenset[str] = frozenset({"trypropelai", "propelbz"})


class SonicDB:
    """AC1: org list, pg_total_relation_size storage bytes, per-schema
    reporting_ingestion_runs sums, client_meetings (Fathom join), client_notion
    (Notion join), chat_sessions (session->org) -- all read-only.

    Connection acquisition delegates to T6's `worker.db.sonic` (the documented
    single choke point for Sonic prod connections) by default. Pass an
    already-open DB-API connection via `conn=` to inject a test double or an
    externally-managed connection; this is the only supported way to bypass
    `worker.db.sonic` -- there is no second, independent DSN-to-connection
    path in this class.
    """

    def __init__(self, conn: Any = None):
        if conn is not None:
            self._conn = conn
            return

        from worker.config import MissingSonicCredentialError
        from worker.db.sonic import open_sonic_connection

        try:
            self._conn = open_sonic_connection()
        except MissingSonicCredentialError as exc:
            raise MissingCredentialError(str(exc)) from exc

    def close(self) -> None:
        self._conn.close()

    def get_all_orgs(self) -> list[dict]:
        """In-scope-org-list source read (AC1 + R5 / ADR-0027). Excludes the
        two R5 orgs (trypropelai, propelbz) by DOMAIN (R5_EXCLUDED_DOMAINS),
        never by numeric org_id, directly in SQL so no caller can accidentally
        treat an unfiltered list as in-scope -- plan.md C2 assigns this
        exclusion to this adapter (see module docstring). ADR-0027: a numeric-
        ID filter does not carry over between Sonic instances (dev vs. prod
        each assign their own serial org_id), so domain is the only
        environment-portable match.

        Org-name gap closure: also selects `sonic.organisation.name` (a real
        varchar column that previously went unread by this adapter) so
        callers can persist a human-readable org name locally
        (`app.persistence.org_name`) instead of only ever having the bare
        numeric id/domain to display. This is the SAME query/connection this
        adapter already made every run -- one additional selected column, not
        a new Sonic access point. `name` is returned as-is (possibly NULL/
        empty if Sonic itself has no name set for that org) -- never
        fabricated here; a caller with no name should fall back to displaying
        org_id. Every existing caller that destructures this method's return
        dicts continues to work unmodified: dict lookups for `org_id`/
        `domain` are unaffected by an additional `name` key being present.
        """
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT id, domain, name FROM sonic.organisation "
                "WHERE active = true AND domain != ALL(%s) ORDER BY id",
                (list(R5_EXCLUDED_DOMAINS),),
            )
            return [
                {"org_id": str(r[0]), "domain": r[1], "name": r[2]} for r in cur.fetchall()
            ]

    def get_storage_bytes(self, schema_name: str) -> int:
        """Direct measurement: exact bytes for one client warehouse schema via
        pg_total_relation_size. A schema that doesn't exist degrades naturally
        to 0 here (a parameterized pg_catalog lookup, not a FROM-clause
        reference) -- this is a genuine, correct zero, unlike
        get_ingested_rows below."""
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

    def get_ingested_rows(self, schema_name: str, period: str) -> int:
        """
        AC2: sums the per-schema reporting_ingestion_runs table (deliveries +
        orders + attributions) for `period` (YYYY-MM). Not every org's
        warehouse schema has this table. Because the schema name is embedded
        directly into FROM {schema}.reporting_ingestion_runs (Postgres must
        resolve that at parse time), a missing table raises UndefinedTable
        rather than returning zero rows.

        Unlike the PoC (which caught this, rolled back, and returned a silent
        0 with only a stderr warning), this productionized version catches
        UndefinedTable, rolls back the aborted transaction (required -- a
        failed statement poisons the rest of the connection otherwise), and
        re-raises as IngestionTableAbsent: a distinct, typed signal the caller
        can catch and turn into a Blocked cell (T11) instead of a
        denominator-corrupting 0.
        """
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
        except psycopg2.errors.UndefinedTable as exc:
            self._conn.rollback()  # required: a failed statement aborts the whole connection otherwise
            raise IngestionTableAbsent(schema_name) from exc

    def get_activity_proxy_rows(self, schema_name: str) -> int:
        """Fallback activity-proxy signal (ADR-0036), used ONLY by
        `app.compute.data_pipeline.resolve_org_row_counts` when a schema is
        verified to exist (`org_warehouse_map.warehouse_schema` is not NULL)
        but that specific schema's `reporting_ingestion_runs` table is absent
        (i.e. `get_ingested_rows` above already raised `IngestionTableAbsent`).

        Sums Postgres's built-in `pg_stat_user_tables` per-table activity
        counters (`n_tup_ins + n_tup_upd + n_tup_del`) across every table in
        `schema_name`. Deliberately NOT `pg_stat_statements` (not installed on
        this Sonic instance as of this writing, and would measure query cost,
        not row activity, a different signal). Queried against
        `pg_stat_user_tables` directly (a system catalog view filtered by
        `schemaname`, not a dynamic `FROM {schema}.table` reference), so a
        schema with zero matching rows (never analyzed / no writes) degrades
        naturally to `0` here -- like `get_storage_bytes` above, this never
        raises for a missing/empty schema; the caller is responsible for
        deciding whether a `0` result means "genuinely no activity" (keep
        excluding the org) or "substitute this real positive sum into the
        row-share denominator" (ADR-0036).
        """
        with self._conn.cursor() as cur:
            cur.execute(
                """
                SELECT COALESCE(SUM(n_tup_ins + n_tup_upd + n_tup_del), 0)
                FROM pg_stat_user_tables
                WHERE schemaname = %s
                """,
                (schema_name,),
            )
            return int(_scalar(cur))

    def get_org_meeting_ids(self, period: str) -> dict[str, str]:
        """Fathom org join. sonic.client_meetings carries org_id AND meeting_id
        on the same row. Returns {meeting_id: org_id}."""
        with self._conn.cursor() as cur:
            cur.execute(
                """
                SELECT meeting_id, org_id::text
                FROM sonic.client_meetings
                WHERE meeting_date >= %s AND meeting_date < (%s::date + interval '1 month')
                """,
                (period + "-01", period + "-01"),
            )
            return {r[0]: r[1] for r in cur.fetchall()}

    def get_org_notion_databases(self) -> dict[str, str]:
        """Notion org join. sonic.client_notion carries org_id and
        notion_database_id directly. Returns {org_id: notion_database_id}."""
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT org_id::text, notion_database_id FROM sonic.client_notion "
                "WHERE notion_database_id IS NOT NULL"
            )
            return {r[0]: r[1] for r in cur.fetchall()}

    def get_session_org_map(self, session_ids: list[str]) -> dict[str, str]:
        """chat_sessions read (AC1): sessionId -> org_id for the given
        session_ids, via sonic.chat_sessions.id = sessionId.

        In the PoC this query lived inside a free-standing function
        (resolve_session_to_org) that opened its OWN separate psycopg2
        connection, outside SonicDB and outside the read-only enforcement
        SonicDB otherwise applies. Folded into SonicDB here so every Sonic
        prod read in this module goes through one read-only-enforced adapter,
        per AC1's explicit listing of chat_sessions alongside the other five
        reads. The session-cost-to-org join/aggregation logic itself
        (resolve_session_to_org's business logic, and the "_unattributed"
        bucket) is compute/orchestration behaviour, not an adapter read --
        that stays out of scope for T7 (T9's job).
        """
        if not session_ids:
            return {}
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT id::text, org_id::text FROM sonic.chat_sessions WHERE id::text = ANY(%s)",
                (list(session_ids),),
            )
            return {r[0]: r[1] for r in cur.fetchall()}

    # ------------------------------------------------------------------
    # T1 (specs/004-gap-vendor-cost-sources) -- three new read-only,
    # parameterized methods for the gap-vendor cost sources (Parallel.ai,
    # E2B -> new `vendor_usage` cost_type, ADR-0037; Customer.io -> a
    # fourth `vendor_saas` slice, ADR-0038). All three follow the exact
    # shape of get_org_meeting_ids/get_session_org_map above: `self._conn.
    # cursor()` context manager, parameterized `cur.execute`, dict-
    # comprehension return, no f-string identifier interpolation (the
    # get_ingested_rows anti-pattern above is deliberately not repeated --
    # none of these five Sonic tables need a dynamic identifier). No new
    # connection (R13) -- all three hang off the existing `self._conn`.
    # ------------------------------------------------------------------

    def get_parallel_ai_task_counts(self, day_start: date, day_end: date) -> dict[str, int]:
        """R1/R2/F-6 (plan.md C3): {org_id: count} of billable Parallel.ai
        "ultra" task-context steps in [day_start, day_end). COUNTs
        `sonic.task_step_updates` rows with step_name IN ('brand_context',
        'copy_context') AND step_status='completed' -- this counts STEPS,
        not distinct tasks, so a task with both completed context steps
        contributes 2 (F-6, taken verbatim as the sponsor-approved metric;
        DG-PARALLEL-METRIC is a T5 sign-off check, not a build gate here).

        `task_step_updates.task_id` and `tasks.task_id` are both `uuid`
        (confirmed via information_schema against the live read-only Sonic
        connection while building this ticket) -- a uuid=uuid join, no cast
        surprise. `org_id` lives on `sonic.tasks`, not `task_step_updates`.

        Uses `jsonb_exists(s.metadata, 'task_id')` rather than the bare
        `metadata ? 'task_id'` operator (RK-6): psycopg2's placeholder
        parser can mis-tokenize a bare `?` as a parameter marker.
        """
        with self._conn.cursor() as cur:
            cur.execute(
                """
                SELECT t.org_id::text, COUNT(*)
                FROM sonic.task_step_updates s
                JOIN sonic.tasks t ON t.task_id = s.task_id
                WHERE s.step_name IN ('brand_context', 'copy_context')
                  AND s.step_status = 'completed'
                  AND jsonb_exists(s.metadata, 'task_id')
                  AND s.step_timestamp >= %s AND s.step_timestamp < %s
                GROUP BY t.org_id
                """,
                (day_start, day_end),
            )
            return {r[0]: int(r[1]) for r in cur.fetchall()}

    def get_e2b_sandbox_histories(self, in_scope_org_ids: list[str]) -> dict[str, list]:
        """R3/R4/F-4 (plan.md C3): {org_id: [sandbox_history entry, ...]} --
        the RAW `sonic.chat_sessions.sandbox_history` jsonb arrays for the
        given in-scope orgs, filtered to non-empty/non-NULL histories only.
        Deliberately returns raw entries; the uptime-clip math (and the
        per-entry shape parsing) lives in app/compute/vendor_usage.py (T2),
        NOT here -- because the per-entry key shape (see DG-E2B-SHAPE
        finding below) needs to be a testable, unit-tested compute-layer
        concern, not baked into an adapter SQL string.

        DG-E2B-SHAPE -- REAL SAMPLE CAPTURED (this ticket, read-only Sonic
        connection, 2026-07-24)
        --------------------------------------------------------------
        Sampled `sonic.chat_sessions.sandbox_history` directly (`SELECT
        sandbox_history FROM sonic.chat_sessions WHERE sandbox_history <>
        '[]'::jsonb LIMIT ...`, and a broader `jsonb_array_elements`
        aggregate scan for a shape census) against real production data via
        the read-only Sonic connection. Findings, recorded verbatim so T2
        does not have to re-derive them:

        1. Each array entry is a JSON object with up to four keys:
           `killed_at` (ISO-8601 string, always present), `kill_reason`
           (string, always present -- observed values: 'session_inactive',
           'session_idle_swept'), `sandbox_id` (string or JSON null), and
           `started_at` (ISO-8601 string -- present ONLY when `sandbox_id`
           is non-null; ABSENT as a key entirely, not merely null, when
           `sandbox_id` is null). This co-occurrence was verified exact
           (zero mismatches) across an 886-entry sample: `has_sandbox_id ==
           has_started_at` for every single entry sampled.

           Two real (anonymized -- sandbox_id is an opaque e2b-generated
           token, not sensitive; timestamps redacted to a fixed sample date)
           example entries, one of each variant:

               {"killed_at": "2026-06-22T13:29:03.286Z",
                "sandbox_id": "ihdbha5c7ee6ak5aybjd0",
                "started_at": "2026-06-22T12:23:05.118Z",
                "kill_reason": "session_inactive"}

               {"killed_at": "2026-06-29T12:36:09.464Z",
                "sandbox_id": None,
                "kill_reason": "session_inactive"}

        2. **The `started_at` (create-epoch) key is MISSING on the majority
           of entries, not merely occasionally null.** Across a live census
           (`jsonb_array_elements` GROUP BY `sandbox_id IS NOT NULL`), 1009
           of 1624 sampled entries (~62%) carry `kill_reason=
           'session_inactive'` with `sandbox_id=None` and NO `started_at`
           key at all; only 615 (~38%) carry both a real `sandbox_id` and a
           `started_at`. All 24 `kill_reason='session_idle_swept'` entries
           observed carried a `sandbox_id`/`started_at` pair. Both entry
           variants are interleaved within the SAME session's array (see a
           real multi-entry session sampled this ticket: killed_at spans
           hours apart between consecutive `sandbox_id=None` entries with no
           intervening `started_at` at all) and persist across the ENTIRE
           observed time range (2026-05-29 through 2026-07-24 at query
           time) -- this is not a one-time schema-migration artifact from
           an old code path; both variants are still being written today.

        3. **This is a genuine open question this ticket (T1) cannot
           resolve on its own, not a guessable shape**: for a majority of
           kill events, there is no recorded create-epoch at all, so a
           literal "per-entry create/kill epoch-diff, clipped to
           [day_start, day_end)" (plan.md C5) cannot be computed for those
           entries from this data alone. Two live hypotheses, NEITHER
           confirmed here: (a) a `sandbox_id=None` kill represents a
           housekeeping sweep that found no sandbox actually alive (i.e.
           genuinely zero uptime for that entry -- safe to skip/contribute
           0) vs (b) it represents a real sandbox whose creation simply
           wasn't recorded (i.e. contributes unknown, non-zero uptime --
           must block, per R5, not silently treated as 0). `sonic.
           chat_sessions` has no other column that disambiguates this
           (checked: `current_sandbox_id` is a live pointer to the
           session's CURRENT sandbox, not a per-history-entry field).
           T2 (which owns `resolve_e2b_uptime_hours`/DG-E2B-SHAPE's actual
           parser decision) must resolve which hypothesis holds -- via
           further live investigation (e.g. correlating `sandbox_id=None`
           kills against any other Sonic signal, or a sponsor/product-owner
           question) -- BEFORE finalizing the E2B parser; this is flagged
           here, not silently assumed either way, because guessing wrong
           produces a silently-wrong dollar figure (RK-1). This finding is
           surfaced to qa-engineer/architect as a live risk to the DG-E2B-
           SHAPE gate's "Branch A vs Branch B" framing: the shape supports
           per-entry epochs for SOME entries but not ALL, which the plan's
           binary Branch A/Branch B framing did not anticipate.
        """
        if not in_scope_org_ids:
            return {}
        with self._conn.cursor() as cur:
            cur.execute(
                """
                SELECT org_id::text, sandbox_history
                FROM sonic.chat_sessions
                WHERE org_id::text = ANY(%s)
                  AND sandbox_history IS NOT NULL
                  AND sandbox_history <> '[]'::jsonb
                """,
                (list(in_scope_org_ids),),
            )
            result: dict[str, list] = {}
            for org_id, history in cur.fetchall():
                result.setdefault(org_id, []).append(history)
            return result

    def get_customer_io_email_deliveries(self, period_ym: str) -> dict[str, int]:
        """R6/R7 (plan.md C3): {org_id: delivered_email_count} for the
        calendar month `period_ym` (YYYY-MM) -- the Customer.io proxy
        signal (message-send count as a stand-in for a per-message rate
        that does not exist, ADR-0038 SS2). `org_id` lives on `sonic.
        notification`, not `sonic.notification_delivery` -- the join is
        required to reach it.

        `delivered_at` NULL-among-`status='delivered'` FINDING (this
        ticket, read-only Sonic connection, 2026-07-24): plan.md's draft
        SQL bounds the period on bare `d.delivered_at >= %s AND
        d.delivered_at < ...`, but `notification_delivery.delivered_at` is
        a NULLABLE column (per information_schema). Checked directly against
        real data: `SELECT count(*) FILTER (WHERE delivered_at IS NULL),
        count(*) FROM sonic.notification_delivery WHERE channel='email' AND
        status='delivered'` returned `(0, 19)` -- ZERO of the 19 real
        channel='email' AND status='delivered' rows in this database have a
        NULL delivered_at. Bare `delivered_at` bounding is therefore
        confirmed safe against real data as of this check; NOT a
        theoretical assumption. (F-5: this table pair is genuinely tiny --
        162 total notification/notification_delivery rows per plan.md,
        consistent with only 19 delivered-email rows overall -- so this
        finding should be re-checked if/when volume grows, but there is no
        NULL-delivered_at row to silently drop today.)
        """
        with self._conn.cursor() as cur:
            cur.execute(
                """
                SELECT n.org_id::text, COUNT(*)
                FROM sonic.notification_delivery d
                JOIN sonic.notification n ON n.id = d.notification_id
                WHERE d.channel = 'email' AND d.status = 'delivered'
                  AND d.delivered_at >= %s AND d.delivered_at < (%s::date + interval '1 month')
                GROUP BY n.org_id
                """,
                (period_ym + "-01", period_ym + "-01"),
            )
            return {r[0]: int(r[1]) for r in cur.fetchall()}


# --------------------------------------------------------------------------
# LangfuseSource -- AC3: v1 (legacy) Metrics API grouped by sessionId, with
# the PoC's 1000-row weekly re-chunk guard. Logic is carried over verbatim
# from the PoC (the algorithm was already correct); only construction-time
# credential validation was added, for the same "pure live, never silently
# proceed with a missing credential" contract as the other adapters.
# --------------------------------------------------------------------------

class LangfuseSource:
    """
    Langfuse's public Metrics API (v1/legacy) -- deliberately NOT direct
    database access, and deliberately NOT the v2 Metrics API. Do not "fix"
    this to v2: v2 forbids grouping by sessionId (declared high-cardinality,
    filter-only), which is the join key to org, and a self-hosted v3
    instance keeps trace/cost data in ClickHouse behind a schema Langfuse's
    own docs disclaim as unstable -- the v1 Metrics API is the intended
    compatibility surface (see poc_org_cost_allocation.py's original
    docstring / notes.md for the full research trail; Non-Approach in
    plan.md records both rejections).
    """

    def __init__(self, host: str, public_key: str, secret_key: str):
        if not (host and public_key and secret_key):
            raise MissingCredentialError(
                "LANGFUSE_HOST/LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY not fully set."
            )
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
        maxes out at 1000). If the cap is hit, this re-queries in weekly
        windows and merges by sessionId (RK6).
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
                merged[session_id] = merged.get(session_id, 0.0) + float(r["sum_totalCost"] or 0.0)
        return merged

    def _query_window(self, from_dt: date, to_dt: date) -> list[dict]:
        import json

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


# --------------------------------------------------------------------------
# Per-period vendor word-count cache (T7/F4 AC4, RK7). Notion's full crawl
# is multi-hour (~2.5-3.5h, notes.md); Fathom's per-meeting transcript fetch
# is cheaper per-call but still real HTTP traffic. RK7's mitigation is
# "cache vendor word counts per period, refreshed at most once per period"
# -- this is a PRECONDITION for ADR-0021's trailing-window sweep (C13):
# without it, a closed month's re-run re-crawls Notion for hours PER
# backfilled month (tasks.md F4 AC4 / C13 AC8).
#
# Keyed by (vendor, key, period) where `key` is a meeting_id or database_id
# and `period` is the YYYY-MM the count was measured for -- deterministic
# across runs for the same period, with no run_id/timestamp in the key, so a
# genuine re-run of the same period is a genuine hit (tasks.md's own
# warning: "a subtly-keyed cache that misses on re-run passes F4 AC4 yet
# blows the sweep's V3 cadence budget").
#
# Two implementations:
#   - InMemoryVendorWordcountCache: process-local dict. Fast, dependency-free,
#     the natural test double -- but does NOT survive a process restart.
#   - FileVendorWordcountCache (the production default): a flat on-disk JSON
#     file, so a closed month's cache entry survives the always-on worker
#     process (ADR-0006) restarting between scheduled sweeps, which an
#     in-memory-only cache could not guarantee.
#
# Deliberately NOT a table in the app-owned Postgres datastore: F4 depends
# only on F2, not F1 -- the source-adapter layer must not require the app
# datastore's migrations to exist in order to function.
# --------------------------------------------------------------------------

class InMemoryVendorWordcountCache:
    """Process-local cache: {(vendor, key, period): value}. Used as the
    default test double and available to any caller that only needs
    within-process reuse (e.g. avoiding duplicate fetches across categories
    within a single run)."""

    def __init__(self) -> None:
        self._store: dict[tuple[str, str, str], int] = {}

    def get(self, vendor: str, key: str, period: str) -> Optional[int]:
        return self._store.get((vendor, key, period))

    def set(self, vendor: str, key: str, period: str, value: int) -> None:
        self._store[(vendor, key, period)] = value


class FileVendorWordcountCache:
    """Default production cache: a flat JSON file on disk, so a cached
    per-period word count survives a worker process restart between
    scheduled sweeps (ADR-0006 always-on host; ADR-0021/0023 trailing
    window). Path defaults to worker.config.get_vendor_wordcount_cache_path()
    (overridable via VENDOR_WORDCOUNT_CACHE_PATH).

    Writes are read-modify-write-whole-file under a lock, then an atomic
    os.replace -- correct and simple for this cache's scale (dozens to a few
    hundred vendor entries per period), not optimized for high write volume.
    A corrupt/unreadable file degrades to an empty cache (i.e. a miss) rather
    than raising, so a damaged cache file can never take down a run -- it
    just costs a re-fetch.
    """

    def __init__(self, path: Optional[str] = None):
        if path is None:
            from worker.config import get_vendor_wordcount_cache_path

            path = get_vendor_wordcount_cache_path()
        self._path = Path(path)
        self._lock = threading.Lock()

    @staticmethod
    def _cache_key(vendor: str, key: str, period: str) -> str:
        return f"{vendor}::{period}::{key}"

    def _read_all(self) -> dict:
        try:
            with open(self._path, "r") as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return {}

    def _write_all(self, data: dict) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._path.with_name(self._path.name + f".tmp{os.getpid()}")
        with open(tmp_path, "w") as f:
            json.dump(data, f)
        os.replace(tmp_path, self._path)

    def get(self, vendor: str, key: str, period: str) -> Optional[int]:
        with self._lock:
            data = self._read_all()
        return data.get(self._cache_key(vendor, key, period))

    def set(self, vendor: str, key: str, period: str, value: int) -> None:
        with self._lock:
            data = self._read_all()
            data[self._cache_key(vendor, key, period)] = value
            self._write_all(data)


_default_cache_instance: Optional["FileVendorWordcountCache"] = None
_default_cache_lock = threading.Lock()


def _default_vendor_wordcount_cache() -> "FileVendorWordcountCache":
    """Lazily-constructed, process-wide singleton FileVendorWordcountCache,
    so every FathomSource/NotionSource built without an explicit `cache=`
    shares one on-disk cache file rather than each racing separate
    read-modify-write cycles against different files."""
    global _default_cache_instance
    with _default_cache_lock:
        if _default_cache_instance is None:
            _default_cache_instance = FileVendorWordcountCache()
        return _default_cache_instance


# --------------------------------------------------------------------------
# FathomSource / NotionSource -- AC4: return word counts; a missing API key
# is a MissingCredentialError at construction time, never a silently-built
# adapter that goes on to produce an empty dict indistinguishable from a real
# measured zero.
# --------------------------------------------------------------------------

class FathomSource:
    """Transcript word counts: GET /recordings/{id}/transcript. Pure live --
    construction raises MissingCredentialError if api_key is falsy, rather
    than allowing a caller to build one and get an empty dict back.

    AC4 / RK7: `word_counts_by_meeting` accepts an optional `period`
    (YYYY-MM). When given, each meeting's word count is served from the
    injected/default cache if already known for that period, and any
    fetched (cache-miss) value is stored back -- so a second call for the
    SAME period never re-fetches an already-cached meeting. `period=None`
    (the default) preserves the original always-live behaviour with no
    caching, so existing callers that don't pass a period are unaffected.

    F8 AC2 (representative-equivalent vendor credential): `base_url`
    (constructor param, falls back to `FATHOM_API_BASE_URL` env, then to
    the real `https://api.fathom.ai/external/v1` default) lets a caller
    point this adapter at a local fixture/mock HTTP server instead of the
    real Fathom API -- e.g. F8's standing verification environment, which
    has no real `FATHOM_API_KEY` (see worker/DEPLOYMENT.md "F8 standing
    V1/V3 verification environment"). This is purely a target-host override:
    every other line of this class's logic (credential-presence contract,
    request/response shape, per-period cache) is unchanged and identical
    whether `base_url` points at the real API or a mock -- the adapter has
    no branch that knows or cares which. Omitting `base_url` entirely (the
    default) is 100% backward compatible with every existing caller/test.
    """

    def __init__(self, api_key: str, cache: Optional[Any] = None, base_url: Optional[str] = None):
        if not api_key:
            raise MissingCredentialError("FATHOM_API_KEY not set.")
        self.api_key = api_key
        self._cache = cache if cache is not None else _default_vendor_wordcount_cache()
        self.base_url = (
            base_url
            or os.environ.get("FATHOM_API_BASE_URL")
            or "https://api.fathom.ai/external/v1"
        ).rstrip("/")

    def word_counts_by_meeting(
        self, meeting_ids: list[str], period: Optional[str] = None
    ) -> dict[str, int]:
        import requests

        counts: dict[str, int] = {}
        to_fetch = list(meeting_ids)
        if period is not None:
            to_fetch = []
            for mid in meeting_ids:
                cached = self._cache.get("fathom", mid, period)
                if cached is not None:
                    counts[mid] = cached
                else:
                    to_fetch.append(mid)

        for mid in to_fetch:
            resp = requests.get(
                f"{self.base_url}/recordings/{mid}/transcript",
                headers={"X-Api-Key": self.api_key},
                timeout=30,
            )
            resp.raise_for_status()
            segments = resp.json()
            word_count = sum(
                len(seg["text"].strip().split()) for seg in segments if seg.get("text")
            )
            counts[mid] = word_count
            if period is not None:
                self._cache.set("fathom", mid, period, word_count)
        return counts


class NotionSource:
    """Page/block word counts via recursive block-children crawl. Pure live --
    same construction-time credential contract as FathomSource.

    AC4 / RK7: `word_count_for_database` accepts an optional `period`
    (YYYY-MM). When given and already cached for that (database_id, period)
    pair, the full crawl (multi-hour worst case, RK7) is skipped entirely and
    the cached value is returned; a cache miss performs the real crawl and
    stores the result. `period=None` (the default) preserves the original
    always-live, uncached behaviour.

    F8 AC2 (representative-equivalent vendor credential): `base_url`
    (constructor param, falls back to `NOTION_API_BASE_URL` env, then to the
    real `https://api.notion.com/v1` default) lets a caller point this
    adapter at a local fixture/mock HTTP server instead of the real Notion
    API -- see `FathomSource`'s identical mechanism/rationale above and
    worker/DEPLOYMENT.md "F8 standing V1/V3 verification environment".
    Omitting `base_url` (the default) is fully backward compatible.
    """

    def __init__(self, api_key: str, cache: Optional[Any] = None, base_url: Optional[str] = None):
        if not api_key:
            raise MissingCredentialError("NOTION_API_KEY not set.")
        self.api_key = api_key
        self._cache = cache if cache is not None else _default_vendor_wordcount_cache()
        self.base_url = (
            base_url
            or os.environ.get("NOTION_API_BASE_URL")
            or "https://api.notion.com/v1"
        ).rstrip("/")

    def word_count_for_database(self, database_id: str, period: Optional[str] = None) -> int:
        if period is not None:
            cached = self._cache.get("notion", database_id, period)
            if cached is not None:
                return cached

        import requests

        headers = {"Authorization": f"Bearer {self.api_key}", "Notion-Version": "2025-09-03"}
        ds = requests.get(
            f"{self.base_url}/databases/{database_id}", headers=headers, timeout=30
        ).json()
        data_source_id = ds["data_sources"][0]["id"]

        total_words = 0
        cursor = None
        while True:
            body = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
            page_resp = requests.post(
                f"{self.base_url}/data_sources/{data_source_id}/query",
                headers=headers,
                json=body,
                timeout=30,
            ).json()
            for page in page_resp.get("results", []):
                total_words += _crawl_page_words(page["id"], headers, base_url=self.base_url)
            if not page_resp.get("has_more"):
                break
            cursor = page_resp.get("next_cursor")

        if period is not None:
            self._cache.set("notion", database_id, period, total_words)
        return total_words


def _crawl_page_words(block_id: str, headers: dict, base_url: str = "https://api.notion.com/v1") -> int:
    import requests

    total, cursor = 0, None
    while True:
        params = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
        resp = requests.get(
            f"{base_url}/blocks/{block_id}/children",
            headers=headers,
            params=params,
            timeout=30,
        ).json()
        for block in resp.get("results", []):
            total += _extract_block_words(block)
            if block.get("has_children"):
                total += _crawl_page_words(block["id"], headers, base_url=base_url)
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
