"""Translates tests/plain-english/backend-test-cases.md's 57 cases (Smoke,
Unit, Functional, Integration) into executable pytest, one dedicated test
function per case, named/commented with its case ID for traceability. Reuses
this repo's existing fixtures/helpers (tests/conftest.py's isolated ephemeral
Postgres, existing fake-adapter classes) rather than re-deriving them, but
every case gets its own test function.
"""
from __future__ import annotations

import atexit
import io
import subprocess
import sys
import time
import uuid
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

import pytest

from tests.conftest import APP_DATABASE_URL, requires_db

# ---------------------------------------------------------------------------
# Shared DB fixture -- scoped TRUNCATE of only the tables this file's cases
# touch, against the isolated ephemeral database tests/conftest.py resolves
# (never the shared APP_DATABASE_URL a live process reads), mirroring the
# `db_conn` pattern in tests/test_org_warehouse_map.py.
# ---------------------------------------------------------------------------


@pytest.fixture()
def db_conn():
    import psycopg2

    from app.db.migrate import run_migrations

    run_migrations(dsn=APP_DATABASE_URL)
    conn = psycopg2.connect(APP_DATABASE_URL)
    with conn.cursor() as cur:
        cur.execute(
            "TRUNCATE cost_fact, job_run, manual_bill_total, org_warehouse_map, "
            "llm_model_cost_line, unattributed_llm RESTART IDENTITY CASCADE"
        )
    conn.commit()
    yield conn
    conn.close()


# ---------------------------------------------------------------------------
# Local, disposable "Sonic double" (BE-S-001, BE-U-001..004): a genuinely
# writable local Postgres container standing in for a misconfigured Sonic
# role, so the read-only enforcement is proven against a role that COULD
# otherwise write -- never a real SONIC_DATABASE_URL (none exists in this
# environment; .env only has a placeholder). Started once per test session
# via docker (confirmed available on this machine) and torn down at exit,
# mirroring tests/conftest.py's own ephemeral-container discipline but
# scoped to this one local double rather than the app-owned datastore.
# ---------------------------------------------------------------------------

_sonic_double = {"name": None, "dsn": None}


def _stop_sonic_double() -> None:
    name = _sonic_double.get("name")
    if name:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, text=True, timeout=30)
        _sonic_double["name"] = None


def _start_sonic_double() -> Optional[str]:
    from shutil import which

    if which("docker") is None:
        return None
    import psycopg2

    name = f"trypropel-pytest-sonicdouble-{uuid.uuid4().hex[:10]}"
    password = "sonicdouble-pytest"
    try:
        subprocess.run(
            [
                "docker", "run", "-d", "--rm", "--name", name, "-p", "127.0.0.1::5432",
                "-e", f"POSTGRES_PASSWORD={password}", "-e", "POSTGRES_DB=sonic_double",
                "postgres:16",
            ],
            check=True, capture_output=True, text=True, timeout=90,
        )
    except Exception:
        return None
    _sonic_double["name"] = name
    atexit.register(_stop_sonic_double)

    port = None
    for _ in range(20):
        try:
            result = subprocess.run(
                ["docker", "port", name, "5432/tcp"], check=True, capture_output=True, text=True, timeout=10,
            )
            port = int(result.stdout.strip().splitlines()[0].rsplit(":", 1)[-1])
            break
        except Exception:
            time.sleep(0.25)
    if port is None:
        _stop_sonic_double()
        return None

    dsn = f"postgresql://postgres:{password}@127.0.0.1:{port}/sonic_double"
    deadline = time.monotonic() + 30
    ready = False
    while time.monotonic() < deadline:
        try:
            conn = psycopg2.connect(dsn, connect_timeout=3)
            conn.close()
            ready = True
            break
        except Exception:
            time.sleep(0.4)
    if not ready:
        _stop_sonic_double()
        return None

    conn = psycopg2.connect(dsn)
    with conn.cursor() as cur:
        cur.execute("CREATE TABLE scratch_writable (val text)")
    conn.commit()
    conn.close()
    _sonic_double["dsn"] = dsn
    return dsn


SONIC_DOUBLE_DSN = _start_sonic_double()

requires_sonic_double = pytest.mark.skipif(
    SONIC_DOUBLE_DSN is None,
    reason=(
        "Could not start a local, disposable Postgres double for the Sonic read-only "
        "invariant tests (docker unavailable, or the container failed to become ready) -- "
        "no real SONIC_DATABASE_URL exists in this environment either (.env only has a "
        "placeholder), so this is a narrow skip rather than a faked pass."
    ),
)


@pytest.fixture()
def sonic_env(monkeypatch):
    from worker import config

    monkeypatch.delenv("SONIC_DATABASE_URL", raising=False)
    monkeypatch.delenv("SONIC_DATABASE_REPLICA_URL", raising=False)
    monkeypatch.delenv("SONIC_STATEMENT_TIMEOUT_MS", raising=False)
    monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)
    monkeypatch.setenv("SONIC_DATABASE_URL", SONIC_DOUBLE_DSN or "")


# ===========================================================================
# Smoke Tests (BE-S-001 .. BE-S-008)
# ===========================================================================


@requires_sonic_double
def test_be_s_001_sonic_connection_is_read_only_at_session_level(sonic_env):
    """BE-S-001 -- Sonic connection is read-only at the session level, independent of role grants."""
    from worker.db import sonic

    with sonic.sonic_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            assert cur.fetchone() == (1,)
        assert conn.readonly is True


def test_be_s_002_single_vendor_day_cost_computation_runs_end_to_end(monkeypatch):
    """BE-S-002 -- A single vendor day-cost computation runs end to end against a fake report."""
    import poc_anthropic_cost_usage as poc
    from app.compute.anthropic_cost import AnthropicCostSource

    from tests.test_anthropic_cost import _make_fake_client_class, _result

    day = date(2026, 7, 15)
    FakeClient, _captured = _make_fake_client_class(
        results=[_result("1000.00", model="claude-opus-4-8")], day_bucket_count=1,
    )
    monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

    report = AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(day)

    assert report.vendor == "anthropic"
    assert isinstance(report.total_usd, Decimal)
    model_sum = sum((m.amount_usd for m in report.by_model), Decimal("0"))
    assert abs(model_sum - report.total_usd) <= Decimal("0.01")


@requires_db
def test_be_s_003_migrations_apply_cleanly_in_order_and_rerun_is_a_noop():
    """BE-S-003 -- App-owned datastore migrations apply cleanly, in order, on a fresh database."""
    import psycopg2
    from psycopg2 import sql

    from app.db.migrate import HELD_OUT_MIGRATIONS, run_migrations

    base_conn = psycopg2.connect(APP_DATABASE_URL)
    base_conn.autocommit = True
    dbname = f"be_s_003_fresh_{uuid.uuid4().hex[:8]}"
    with base_conn.cursor() as cur:
        cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
    base_conn.close()

    fresh_dsn = APP_DATABASE_URL.rsplit("/", 1)[0] + f"/{dbname}"
    try:
        applied_first = run_migrations(dsn=fresh_dsn)
        assert applied_first, "expected the v1 migration set to apply on a fresh database"
        assert any(f.startswith("0001") for f in applied_first)
        assert not (set(applied_first) & HELD_OUT_MIGRATIONS), "0007/0008 must stay held out by default"

        applied_second = run_migrations(dsn=fresh_dsn)
        assert applied_second == [], "re-running the migrator must be a no-op"
    finally:
        cleanup_conn = psycopg2.connect(APP_DATABASE_URL)
        cleanup_conn.autocommit = True
        with cleanup_conn.cursor() as cur:
            cur.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(dbname)))
        cleanup_conn.close()


@requires_db
def test_be_s_004_minimal_cost_fact_produced_and_upserted(db_conn):
    """BE-S-004 -- A minimal cost fact can be produced and upserted into the app's own datastore."""
    from app.persistence.cost_fact import upsert_cost_facts
    from app.persistence.job_run import start_job_run
    from app.persistence.records import CostFactRecord

    run_id = start_job_run(db_conn, trigger="manual", triggered_by="be-s-004", period=date(2026, 7, 1))
    record = CostFactRecord(
        org_id=990001, cost_type="infra_storage", period=date(2026, 7, 1), state="computed",
        amount_usd=Decimal("12.34"), method="byte-share",
    )
    upsert_cost_facts(db_conn, run_id, [record])
    db_conn.commit()

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT amount_usd, state FROM cost_fact WHERE org_id = %s AND cost_type = %s AND period = %s",
            (990001, "infra_storage", date(2026, 7, 1)),
        )
        rows = cur.fetchall()
    assert len(rows) == 1
    assert rows[0] == (Decimal("12.34"), "computed")


@requires_db
def test_be_s_005_sc2_coverage_cli_runs_and_produces_a_verdict(db_conn, capsys):
    """BE-S-005 -- The SC2 coverage check CLI runs and produces a clear pass/fail verdict."""
    import app.cli.sc2_coverage_check as cli

    cli.fetch_in_scope_org_ids = lambda: []
    exit_code = cli.run(date(2026, 7, 1), APP_DATABASE_URL)
    out = capsys.readouterr().out

    assert exit_code == 0
    assert "SC2 coverage PASSED" in out


@requires_db
def test_be_s_006_costs_api_returns_well_formed_payload_for_default_range(db_conn):
    """BE-S-006 -- The costs API response builder returns a well-formed payload for the default range."""
    from app.web.costs_api import fetch_costs_response

    response = fetch_costs_response(db_conn, from_param=None, to_param=None)

    assert isinstance(response, dict)
    assert "orgs" in response


def test_be_s_007_refresh_endpoint_accepts_no_period_and_resolves_current_month():
    """BE-S-007 -- The refresh endpoint accepts a request with no period and resolves one."""
    from app.web.refresh import handle_refresh_request
    from worker.scheduler import DispatchOutcome, current_period

    class _FakeScheduler:
        def dispatch_refresh(self, *, triggered_by=None, period=None):
            return DispatchOutcome(status="accepted", period=period or current_period(), future=None)

    status_code, body = handle_refresh_request(_FakeScheduler(), period_raw=None)

    assert status_code == 202
    assert body["status"] in ("accepted", "skipped_concurrent", "rate_limited")
    assert body["period"] == current_period().strftime("%Y-%m")


@requires_db
def test_be_s_008_manual_bill_total_cli_writes_row_gate_reads_computed(db_conn):
    """BE-S-008 -- The manual bill total CLI writes a row the compute-layer gate reads back as computed."""
    from app.cli.manual_bill_total import upsert_manual_bill_total
    from app.compute.manual_totals import resolve_category_total

    upsert_manual_bill_total(
        db_conn, cost_type="infra_storage", vendor_slice=None, period=date(2026, 7, 1),
        amount_usd=Decimal("500.00"), entered_by="finops@example.com", source="be-s-008",
    )
    outcome, value = resolve_category_total(db_conn, "infra_storage", None, date(2026, 7, 1))
    assert (outcome, value) == ("computed", Decimal("500.00"))


# ===========================================================================
# Unit Tests (BE-U-001 .. BE-U-026)
# ===========================================================================


@requires_sonic_double
def test_be_u_001_sonic_connection_rejects_insert(sonic_env):
    """BE-U-001 -- Sonic connection rejects an INSERT even when the underlying role has write grants."""
    import psycopg2.errors
    from worker.db import sonic

    with sonic.sonic_connection() as conn:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
                cur.execute("INSERT INTO scratch_writable (val) VALUES ('should not land')")

    verify_conn = __import__("psycopg2").connect(SONIC_DOUBLE_DSN)
    try:
        with verify_conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM scratch_writable")
            assert cur.fetchone()[0] == 0
    finally:
        verify_conn.close()


@requires_sonic_double
def test_be_u_002_sonic_connection_rejects_ddl(sonic_env):
    """BE-U-002 -- Sonic connection rejects DDL (CREATE TABLE)."""
    import psycopg2.errors
    from worker.db import sonic

    with sonic.sonic_connection() as conn:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
                cur.execute("CREATE TABLE should_not_exist (id serial)")


@requires_sonic_double
def test_be_u_003_sonic_connection_enforces_bounded_statement_timeout(monkeypatch, sonic_env):
    """BE-U-003 -- Sonic connection enforces a bounded statement timeout."""
    import psycopg2.errors
    from worker.db import sonic

    monkeypatch.setenv("SONIC_STATEMENT_TIMEOUT_MS", "200")
    with sonic.sonic_connection() as conn:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.QueryCanceled):
                cur.execute("SELECT pg_sleep(2)")


def test_be_u_004_sonic_adapter_with_no_credential_fails_closed(monkeypatch):
    """BE-U-004 -- Constructing the Sonic adapter with no credential fails closed, never proceeds silently."""
    from worker import config
    from worker.db import sonic

    monkeypatch.delenv("SONIC_DATABASE_URL", raising=False)
    monkeypatch.delenv("SONIC_DATABASE_REPLICA_URL", raising=False)
    monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)
    with pytest.raises(config.MissingSonicCredentialError):
        sonic.open_sonic_connection()


def test_be_u_005_anthropic_day_report_refuses_current_and_future_utc_day(monkeypatch):
    """BE-U-005 -- Anthropic day report refuses to query the current, still-open UTC day."""
    import poc_anthropic_cost_usage as poc
    from app.compute.anthropic_cost import AnthropicCostSource, VendorDataNotYetAvailableError

    from tests.test_anthropic_cost import _make_fake_client_class

    FakeClient, captured = _make_fake_client_class(results=[], day_bucket_count=1)
    monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)
    source = AnthropicCostSource(admin_api_key="sk-ant-admin01-fake")

    today = datetime.now(timezone.utc).date()
    with pytest.raises(VendorDataNotYetAvailableError):
        source.day_report(today)
    assert "call_args" not in captured

    tomorrow = today + timedelta(days=1)
    with pytest.raises(VendorDataNotYetAvailableError):
        source.day_report(tomorrow)
    assert "call_args" not in captured


def test_be_u_006_anthropic_day_report_rejects_wrong_bucket_count(monkeypatch):
    """BE-U-006 -- Anthropic day report rejects a response with the wrong number of day-buckets."""
    import poc_anthropic_cost_usage as poc
    from app.compute.anthropic_cost import AnthropicCostSource, VendorReportError

    from tests.test_anthropic_cost import _make_fake_client_class

    past_day = date(2026, 7, 10)

    for bucket_count in (0, 2):
        FakeClient, _captured = _make_fake_client_class(results=[], day_bucket_count=bucket_count)
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)
        with pytest.raises(VendorReportError):
            AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(past_day)


def test_be_u_007_vendor_day_report_reconciliation_enforced_at_construction():
    """BE-U-007 -- A vendor day report's per-model amounts must reconcile with its total within tolerance."""
    from app.compute.anthropic_cost import ModelAmount, VendorDayReport, VendorReportError

    with pytest.raises(VendorReportError):
        VendorDayReport(
            vendor="anthropic", day=date(2026, 7, 10), total_usd=Decimal("10.00"),
            by_model=(ModelAmount(model="claude-opus-4-8", amount_usd=Decimal("5.00"), method="admin_api_model"),),
        )


def test_be_u_008_openai_by_model_entries_always_best_effort(monkeypatch):
    """BE-U-008 -- OpenAI per-model breakdown entries are always tagged as best-effort, never renamed."""
    import poc_openai_cost_usage as poc
    from app.compute.openai_cost import METHOD_LINEITEM_BESTEFFORT, OpenAICostSource

    day = date(2026, 7, 10)

    class _FakeOpenAIClient:
        def __init__(self, admin_api_key):
            pass

        def get_cost_buckets(self, start_time, end_time, group_by, limit):
            return [{
                "object": "bucket", "start_time": start_time, "end_time": end_time,
                "results": [{
                    "object": "organization.costs.result",
                    "amount": {"value": 12.34, "currency": "usd"},
                    "line_item": "gpt-4o completions",
                }],
            }]

    monkeypatch.setattr(poc, "OpenAICostsClient", _FakeOpenAIClient)

    report = OpenAICostSource(admin_api_key="sk-admin-openai-xyz").day_report(day)

    assert len(report.by_model) == 1
    label, amount, method = report.by_model[0]
    assert label == "gpt-4o completions"
    assert method == METHOD_LINEITEM_BESTEFFORT


def test_be_u_009_azure_cognitive_services_excluded_even_inside_airbyte_rg():
    """BE-U-009 -- Azure line classification excludes Cognitive Services lines from every bucket."""
    from poc_azure_cost_usage import RT_COGNITIVE_ACCOUNT
    from app.compute.azure_infra_cost import classify_line

    assert classify_line(RT_COGNITIVE_ACCOUNT, "OpenAI", "airbyte") is None


def test_be_u_010_azure_postgres_flexible_split_by_category_substring():
    """BE-U-010 -- Azure line classification splits a PostgreSQL Flexible Server line by category substring."""
    from poc_azure_cost_usage import RT_POSTGRES_FLEXIBLE
    from app.compute.azure_infra_cost import UnmappedAzureLineError, classify_line

    assert classify_line(RT_POSTGRES_FLEXIBLE, "Storage IO", "rg") == "infra_storage"
    assert classify_line(RT_POSTGRES_FLEXIBLE, "vCore Compute", "rg") == "infra_shared"
    with pytest.raises(UnmappedAzureLineError):
        classify_line(RT_POSTGRES_FLEXIBLE, "Backup Retention", "rg")


def test_be_u_011_azure_aggregation_refuses_empty_result_as_genuine_zero():
    """BE-U-011 -- Azure aggregation refuses to treat a subscription-wide empty result as a genuine zero bill."""
    from app.compute.azure_infra_cost import AzureReportError, classify_and_aggregate

    from tests.test_azure_infra_cost import _report

    with pytest.raises(AzureReportError):
        classify_and_aggregate(_report([]))


def test_be_u_012_bucket_bill_state_cannot_be_blocked_with_an_amount():
    """BE-U-012 -- A bucket bill state cannot be constructed as blocked while also carrying a dollar amount."""
    from app.compute.azure_infra_cost import BucketBillState

    with pytest.raises(ValueError):
        BucketBillState(
            outcome="blocked", amount_usd=Decimal("10.00"), numerator_degraded=False,
            excluded_line_count=0, note="should not be allowed",
        )


@requires_db
def test_be_u_013_zero_dollar_manual_total_is_computed_never_absent(db_conn):
    """BE-U-013 -- A manually entered $0.00 monthly total is treated as computed, never as absent."""
    from app.cli.manual_bill_total import upsert_manual_bill_total
    from app.compute.manual_totals import resolve_category_total

    upsert_manual_bill_total(
        db_conn, cost_type="data_pipeline", vendor_slice=None, period=date(2026, 7, 1),
        amount_usd=Decimal("0.00"), entered_by="finops@example.com", source="be-u-013",
    )
    outcome, value = resolve_category_total(db_conn, "data_pipeline", None, date(2026, 7, 1))
    assert outcome == "computed"
    assert value == Decimal("0.00")


@requires_db
def test_be_u_014_absent_manual_total_blocks_never_defaults_to_zero(db_conn):
    """BE-U-014 -- Absence of a manual bill total row blocks the category, never defaults to zero."""
    from app.compute.manual_totals import resolve_category_total

    outcome, reason = resolve_category_total(db_conn, "infra_shared", None, date(2026, 7, 1))
    assert outcome == "blocked"
    assert "no manual_bill_total" in reason


def test_be_u_015_all_zero_measured_pool_computes_zero_not_blocked():
    """BE-U-015 -- A vendor/SaaS pool with every measured org genuinely at zero computes $0.00, not Blocked."""
    from app.compute.vendor_saas import compute_fathom_slice

    rows = compute_fathom_slice(
        date(2026, 7, 1), ["1", "2"], {"1": Decimal("0"), "2": Decimal("0")},
        ("computed", Decimal("120.00")),
    )
    assert {r.state for r in rows} == {"computed"}
    assert all(r.amount_usd == Decimal("0.00") for r in rows)


def test_be_u_016_block_whole_pool_ruling_blocks_every_org_when_one_unmeasurable():
    """BE-U-016 -- The block-whole-pool ruling blocks every org in the pool when even one org is unmeasurable."""
    from app.compute.vendor_saas import POOL_RULING_BLOCK_WHOLE_POOL, compute_notion_slice

    rows = compute_notion_slice(
        date(2026, 7, 1), ["1", "2"], {"1": Decimal("500")}, ["2"],
        ("computed", Decimal("60.00")), pool_ruling=POOL_RULING_BLOCK_WHOLE_POOL,
    )
    assert {r.org_id: r.state for r in rows} == {"1": "blocked", "2": "blocked"}


def test_be_u_017_r5_exclusion_matches_by_domain_not_hardcoded_id():
    """BE-U-017 -- R5 org exclusion matches by Sonic organisation domain, never by a hardcoded numeric id."""
    from app.compute.org_scope import is_excluded_domain, resolve_in_scope_org_ids

    class _FakeSonicDB:
        def get_all_orgs(self):
            return [
                {"org_id": "4", "domain": "trypropelai"},
                {"org_id": "9001", "domain": "propelbz"},
                {"org_id": "52", "domain": "tryedencom"},
            ]

    assert is_excluded_domain("trypropelai")
    assert is_excluded_domain("propelbz")
    assert resolve_in_scope_org_ids(_FakeSonicDB()) == ["52"]


def test_be_u_018_parallel_ai_cost_is_task_count_times_rate_quantized():
    """BE-U-018 -- Parallel.ai usage cost is computed as task count times the published rate, quantized to cents."""
    from app.compute.vendor_usage import PARALLEL_AI_RATE_USD, compute_parallel_ai_slice

    rows = compute_parallel_ai_slice(date(2026, 7, 10), ["1"], {"1": 7})
    assert rows[0].amount_usd == (Decimal(7) * PARALLEL_AI_RATE_USD).quantize(Decimal("0.01"))


def test_be_u_019_e2b_still_open_sandbox_uptime_clips_to_now():
    """BE-U-019 -- E2B usage cost correctly clips a still-open sandbox's uptime to "now," not treating it as an error."""
    from app.compute.vendor_usage import resolve_e2b_uptime_hours

    day = date(2026, 7, 10)
    now = datetime(2026, 7, 10, 6, 0, tzinfo=timezone.utc)
    entry = {"sandbox_id": "sbx-1", "started_at": "2026-07-10T04:00:00.000Z"}

    class _FakeSonicDB:
        def get_e2b_sandbox_histories(self, org_ids):
            return {"1": [[entry]]}

    hours, reason = resolve_e2b_uptime_hours(_FakeSonicDB(), ["1"], day, now_fn=lambda: now)
    assert reason is None
    assert hours["1"] == Decimal("2")  # 04:00 -> 06:00 (now), clipped


def test_be_u_020_e2b_unrecognized_entry_shape_blocks_whole_slice():
    """BE-U-020 -- E2B usage blocks the whole slice on a genuinely unrecognized sandbox_history entry shape."""
    from app.compute.vendor_usage import resolve_e2b_uptime_hours

    day = date(2026, 7, 10)
    bad_entry = {"sandbox_id": None, "kill_reason": "some_other_reason", "killed_at": "2026-07-10T05:00:00.000Z"}

    class _FakeSonicDB:
        def get_e2b_sandbox_histories(self, org_ids):
            return {"1": [[bad_entry]]}

    result, reason = resolve_e2b_uptime_hours(_FakeSonicDB(), ["1"], day)
    assert result == {}
    assert reason is not None and "unparseable" in reason


def test_be_u_021_llm_split_blocks_only_the_failed_vendor():
    """BE-U-021 -- LLM per-vendor split blocks only the vendor whose Admin API failed."""
    from app.compute.anthropic_cost import VendorReportError as AnthropicVendorReportError
    from app.compute.llm_cost import compute_llm_cost_facts

    from app.compute.langfuse_vendor_share import LangfuseDayVendorShare
    from tests.test_llm_cost import _FakeLangfuseVendorShare, _FakeVendorDayReport, _by_vendor

    day = date(2026, 7, 10)
    openai_report = _FakeVendorDayReport(vendor="openai", total_usd=Decimal("10.00"), by_model=())
    langfuse = _FakeLangfuseVendorShare(
        LangfuseDayVendorShare(day=day, session_costs_by_vendor=_by_vendor(openai={"s1": 5.0}, anthropic={}))
    )

    def _anthropic_fn(period):
        raise AnthropicVendorReportError("boom")

    result = compute_llm_cost_facts(
        in_scope_org_ids=["1"], period=day, run_id=None,
        vendor_day_report_fns={"anthropic": _anthropic_fn, "openai": lambda p: openai_report},
        langfuse_vendor_share=langfuse, session_org_resolver=lambda ids: {"s1": "1"},
    )

    by_vendor = {f.vendor: f for f in result.cost_facts}
    assert by_vendor["anthropic"].state == "blocked"
    assert by_vendor["openai"].state == "computed"


def test_be_u_022_llm_blocks_when_denominator_zero_but_real_total_nonzero():
    """BE-U-022 -- LLM split blocks a vendor with a nonzero real total but a genuinely zero Langfuse denominator."""
    from app.compute.llm_cost import compute_llm_cost_facts

    from app.compute.langfuse_vendor_share import LangfuseDayVendorShare
    from tests.test_llm_cost import _FakeLangfuseVendorShare, _FakeVendorDayReport, _by_vendor

    day = date(2026, 7, 10)
    openai_report = _FakeVendorDayReport(vendor="openai", total_usd=Decimal("10.00"), by_model=())
    anthropic_report = _FakeVendorDayReport(vendor="anthropic", total_usd=Decimal("0.00"), by_model=())
    langfuse = _FakeLangfuseVendorShare(
        LangfuseDayVendorShare(day=day, session_costs_by_vendor=_by_vendor(openai={}, anthropic={}))
    )

    result = compute_llm_cost_facts(
        in_scope_org_ids=["1"], period=day, run_id=None,
        vendor_day_report_fns={"anthropic": lambda p: anthropic_report, "openai": lambda p: openai_report},
        langfuse_vendor_share=langfuse, session_org_resolver=lambda ids: {},
    )

    by_vendor = {f.vendor: f for f in result.cost_facts}
    assert by_vendor["openai"].state == "blocked"


def test_be_u_023_out_of_scope_org_session_dropped_from_numerator_and_unattributed():
    """BE-U-023 -- A session resolving to a real, out-of-scope org is dropped from both numerator and unattributed."""
    from app.compute.llm_cost import _split_by_org

    org_costs, unattributed = _split_by_org(
        {"s1": 5.0, "s2": 3.0}, {"s1": "999"}, scoped_orgs=["1", "2"],
    )
    assert org_costs == {}
    assert unattributed == 3.0  # only s2 (unresolved); s1 (real, out-of-scope) is dropped entirely


def test_be_u_024_unrecognized_langfuse_model_bucketed_unmapped():
    """BE-U-024 -- An unrecognized Langfuse model name is bucketed as unmapped, never silently assigned."""
    from app.compute.langfuse_vendor_share import VENDOR_UNMAPPED, map_model_to_vendor

    assert map_model_to_vendor("some-unknown-model") == VENDOR_UNMAPPED
    assert map_model_to_vendor(None) == VENDOR_UNMAPPED
    assert map_model_to_vendor("") == VENDOR_UNMAPPED


def test_be_u_025_cost_fact_record_rejects_mismatched_vendor_slice():
    """BE-U-025 -- A cost fact record rejects a vendor_slice that does not belong to its cost_type."""
    from app.persistence.records import CostFactRecord, CostFactValidationError

    with pytest.raises(CostFactValidationError):
        CostFactRecord(
            org_id=1, cost_type="llm", period=date(2026, 7, 10), state="blocked",
            vendor_slice="hubspot", blocked_reason="x",
        )


def test_be_u_026_cost_fact_record_enforces_calendar_grain_per_cost_type():
    """BE-U-026 -- A cost fact record enforces the correct calendar-grain rule per cost_type."""
    from app.persistence.records import CostFactRecord, CostFactValidationError

    with pytest.raises(CostFactValidationError):
        CostFactRecord(
            org_id=1, cost_type="vendor_saas", period=date(2026, 7, 15), state="blocked",
            vendor_slice="hubspot", blocked_reason="x",
        )

    record = CostFactRecord(
        org_id=1, cost_type="llm", period=date(2026, 7, 15), state="blocked",
        vendor_slice="openai", blocked_reason="x",
    )
    assert record.period == date(2026, 7, 15)


# ===========================================================================
# Functional Tests (BE-F-001 .. BE-F-013)
# ===========================================================================


def test_be_f_001_azure_lines_produce_bucketed_storage_and_shared_infra_facts():
    """BE-F-001 -- Given raw Azure usage lines, produces correctly bucketed per-org storage/shared-infra facts."""
    from poc_azure_cost_usage import RT_COGNITIVE_ACCOUNT, RT_STORAGE_ACCOUNT, RT_VM
    from app.compute.azure_infra_cost import classify_and_aggregate
    from app.compute.storage_shared_infra import compute_shared_infra_slice, compute_storage_slice

    from tests.test_azure_infra_cost import _line, _report

    lines = [
        _line(resource_type=RT_STORAGE_ACCOUNT, category="Storage", method="computed", amount_usd=100.0),
        _line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=50.0),
        _line(resource_type=RT_COGNITIVE_ACCOUNT, category="OpenAI", method="computed", amount_usd=999.0),
        _line(resource_type=RT_VM, category="Virtual Machine", method="unavailable", amount_usd=None),
    ]
    bucket_states, details = classify_and_aggregate(_report(lines))

    assert bucket_states["infra_storage"].amount_usd == Decimal("100.0000")
    assert bucket_states["infra_shared"].amount_usd == Decimal("50.0000")
    assert bucket_states["infra_shared"].numerator_degraded is True
    assert all(d.bucket is None for d in details if d.resource_type == RT_COGNITIVE_ACCOUNT)

    metric_by_org = {"1": Decimal("300"), "2": Decimal("700")}
    storage_rows = compute_storage_slice(
        date(2026, 7, 10), ["1", "2"], metric_by_org, {}, bucket_states["infra_storage"],
    )
    shared_rows = compute_shared_infra_slice(
        date(2026, 7, 10), ["1", "2"], metric_by_org, {}, bucket_states["infra_shared"],
    )
    assert all(r.pool_degraded is True for r in shared_rows)
    assert all(r.state == "computed" for r in storage_rows)


def test_be_f_002_llm_split_reconciles_to_real_totals_with_unattributed():
    """BE-F-002 -- compute_llm_cost_facts splits each vendor's total by Langfuse session-cost share, reconciles."""
    from app.compute.llm_cost import compute_llm_cost_facts

    from app.compute.langfuse_vendor_share import LangfuseDayVendorShare
    from tests.test_llm_cost import _FakeLangfuseVendorShare, _FakeVendorDayReport, _by_vendor

    day = date(2026, 7, 10)
    openai_report = _FakeVendorDayReport(vendor="openai", total_usd=Decimal("100.00"), by_model=())
    anthropic_report = _FakeVendorDayReport(vendor="anthropic", total_usd=Decimal("50.00"), by_model=())
    langfuse = _FakeLangfuseVendorShare(
        LangfuseDayVendorShare(
            day=day,
            session_costs_by_vendor=_by_vendor(
                openai={"s1": 3.0, "s2": 1.0, "s3": 1.0}, anthropic={"s1": 2.0, "s3": 1.0}
            ),
        )
    )

    result = compute_llm_cost_facts(
        in_scope_org_ids=["1", "2"], period=day, run_id=None,
        vendor_day_report_fns={"anthropic": lambda p: anthropic_report, "openai": lambda p: openai_report},
        langfuse_vendor_share=langfuse, session_org_resolver=lambda ids: {"s1": "1", "s2": "2"},
        compute_informational=False,
    )

    for vendor, report in (("openai", openai_report), ("anthropic", anthropic_report)):
        org_total = sum(
            f.amount_usd for f in result.cost_facts if f.vendor == vendor and f.state == "computed"
        )
        unattributed = next(u.amount_usd for u in result.unattributed if u.vendor == vendor)
        assert abs((org_total + unattributed) - report.total_usd) <= Decimal("0.02")


def test_be_f_003_notion_pool_blocks_missing_org_computes_sibling_degraded():
    """BE-F-003 -- A word-count pool with one org missing data blocks that org while siblings compute degraded.

    Deviation, flagged: this case's title names Fathom, but `compute_fathom_slice`
    hardcodes `unmeasurable_org_ids=[]` and structurally cannot express a per-org
    unmeasurable outcome -- only `compute_notion_slice` (same shared `_compute_pool`
    engine, same show-but-flag semantics) does. Exercised against Notion instead,
    since that is the real code path this case's behavior describes.
    """
    from app.compute.vendor_saas import compute_notion_slice

    rows = compute_notion_slice(
        date(2026, 7, 1), ["1", "2"], {"1": Decimal("500")}, ["2"],
        ("computed", Decimal("60.00")),
    )
    by_org = {r.org_id: r for r in rows}
    assert by_org["2"].state == "blocked"
    assert "no notion" in by_org["2"].blocked_reason
    assert by_org["1"].state == "computed"
    assert by_org["1"].pool_degraded is True


@requires_db
def test_be_f_004_storage_cell_blocks_with_no_mapping_computes_once_verified(db_conn):
    """BE-F-004 -- An org's storage/shared-infra cell blocks with no active warehouse mapping, computes once verified."""
    from app.compute.storage_shared_infra import resolve_storage_metric
    from app.persistence.org_warehouse_map import OrgWarehouseMapping, upsert_org_warehouse_mapping

    class _FakeSonicDB:
        def get_storage_bytes(self, schema):
            return 12345

    # Case A: no active mapping row at all.
    metric_by_org, unmeasurable = resolve_storage_metric(db_conn, _FakeSonicDB(), ["990010"])
    assert "990010" in unmeasurable
    assert "990010" not in metric_by_org

    # Case B: an active, real mapping.
    upsert_org_warehouse_mapping(
        db_conn, OrgWarehouseMapping(org_id=990010, warehouse_schema="somewarehouse", verified_by="be-f-004"),
    )
    db_conn.commit()
    metric_by_org, unmeasurable = resolve_storage_metric(db_conn, _FakeSonicDB(), ["990010"])
    assert "990010" not in unmeasurable
    assert metric_by_org["990010"] == Decimal("12345")


@requires_db
def test_be_f_005_manual_bill_gate_blocks_until_entered_then_computes(db_conn):
    """BE-F-005 -- The manual-bill gate blocks a vendor/SaaS slice with zero fabricated rows until entered."""
    from app.cli.manual_bill_total import upsert_manual_bill_total
    from app.compute.manual_totals import resolve_category_total
    from app.compute.vendor_saas import compute_hubspot_slice

    period = date(2026, 7, 1)
    bill_state = resolve_category_total(db_conn, "vendor_saas", "hubspot", period)
    rows = compute_hubspot_slice(period, ["1", "2"], {"1": Decimal("10"), "2": Decimal("20")}, bill_state)
    assert all(r.state == "blocked" for r in rows)
    assert all(r.amount_usd is None for r in rows)

    upsert_manual_bill_total(
        db_conn, cost_type="vendor_saas", vendor_slice="hubspot", period=period,
        amount_usd=Decimal("300.00"), entered_by="finops@example.com", source="be-f-005",
    )
    bill_state = resolve_category_total(db_conn, "vendor_saas", "hubspot", period)
    rows = compute_hubspot_slice(period, ["1", "2"], {"1": Decimal("10"), "2": Decimal("20")}, bill_state)
    assert all(r.state == "computed" for r in rows)
    assert sum(r.amount_usd for r in rows) == Decimal("300.00")


def test_be_f_006_day_hasnt_closed_yet_provisional_estimate_self_corrects():
    """BE-F-006 -- The provisional Langfuse estimate is clearly labeled and later self-corrects."""
    from app.compute.anthropic_cost import VendorDataNotYetAvailableError
    from app.compute.llm_cost import METHOD_LANGFUSE_ESTIMATE_PROVISIONAL, compute_llm_cost_facts

    from app.compute.langfuse_vendor_share import LangfuseDayVendorShare
    from tests.test_llm_cost import _FakeLangfuseVendorShare, _FakeVendorDayReport, _by_vendor

    today = datetime.now(timezone.utc).date()
    openai_report = _FakeVendorDayReport(vendor="openai", total_usd=Decimal("10.00"), by_model=())
    langfuse = _FakeLangfuseVendorShare(
        LangfuseDayVendorShare(
            day=today, session_costs_by_vendor=_by_vendor(openai={"s1": 4.0}, anthropic={"s1": 6.0})
        )
    )

    def _not_yet(period):
        raise VendorDataNotYetAvailableError("today has not closed")

    result_today = compute_llm_cost_facts(
        in_scope_org_ids=["1"], period=today, run_id=None,
        vendor_day_report_fns={"anthropic": _not_yet, "openai": lambda p: openai_report},
        langfuse_vendor_share=langfuse, session_org_resolver=lambda ids: {"s1": "1"},
    )
    anthropic_today = next(f for f in result_today.cost_facts if f.vendor == "anthropic")
    assert anthropic_today.state == "computed"
    assert anthropic_today.method == METHOD_LANGFUSE_ESTIMATE_PROVISIONAL
    assert anthropic_today.proxy_share is None
    assert result_today.model_lines_by_vendor["anthropic"] == []

    # "Tomorrow" -- the same calendar day, now with the real Admin API total.
    real_anthropic_report = _FakeVendorDayReport(
        vendor="anthropic", total_usd=Decimal("60.00"), by_model=(),
    )
    result_reconciled = compute_llm_cost_facts(
        in_scope_org_ids=["1"], period=today, run_id=None,
        vendor_day_report_fns={"anthropic": lambda p: real_anthropic_report, "openai": lambda p: openai_report},
        langfuse_vendor_share=langfuse, session_org_resolver=lambda ids: {"s1": "1"},
    )
    anthropic_reconciled = next(f for f in result_reconciled.cost_facts if f.vendor == "anthropic")
    assert anthropic_reconciled.method != METHOD_LANGFUSE_ESTIMATE_PROVISIONAL


def test_be_f_007_sc2_coverage_flags_missing_duplicated_and_fabricated_zero():
    """BE-F-007 -- SC2 coverage evaluation independently flags a missing cell, a duplicate cell, and a fabricated $0.00."""
    from app.compute.orchestrator import CATEGORY_SLICES
    from app.verification.sc2_coverage import evaluate_sc2_coverage

    in_scope = (1,)
    period = date(2026, 7, 1)
    every_cell = [
        (1, cost_type, slice_, "blocked", None, 1)
        for cost_type, slices in CATEGORY_SLICES.items() for slice_ in slices
    ]
    # (a) drop the first cell entirely (missing).
    missing_cell = every_cell.pop(0)
    # (b) duplicate the next remaining cell.
    every_cell.append(every_cell[0])
    # (c) a fabricated $0.00 row not marked state='computed'.
    every_cell.append((1, "infra_storage", None, "blocked", Decimal("0"), 1))

    report = evaluate_sc2_coverage(every_cell, in_scope_org_ids=in_scope, period=period)

    assert (missing_cell[0], missing_cell[1], missing_cell[2]) in report.missing
    assert report.duplicated
    assert report.zero_dollar_not_computed_rows
    assert report.passed is False


def test_be_f_008_org_warehouse_verification_records_explicit_empty_schema_state():
    """BE-F-008 -- Org warehouse verification records an explicit no-schema state for an empty schema."""
    from app.verification.org_warehouse_verification import SchemaFacts, SonicOrg, verify_org

    org = SonicOrg(org_id=58, domain="xbnkapp", name="Xbnk", active=True)
    result = verify_org(org, {"xbnkapp": SchemaFacts(exists_in_pg_namespace=True, table_count=0)})

    assert result.warehouse_schema is None
    assert "0 tables" in result.evidence


@requires_db
def test_be_f_009_internal_org_informational_figures_never_alter_customer_rows(db_conn):
    """BE-F-009 -- Internal-org (65/780) informational figures never alter any customer-facing cost_fact row."""
    from app.compute.azure_infra_cost import BucketBillState
    from app.compute.internal_org_cost import compute_storage_shared_infra_informational_records
    from app.compute.storage_shared_infra import compute_storage_slice
    from app.persistence.org_warehouse_map import OrgWarehouseMapping, upsert_org_warehouse_mapping

    period = date(2026, 7, 1)
    customer_metric_by_org = {"990020": Decimal("100"), "990021": Decimal("300")}
    bill_state = BucketBillState(
        outcome="computed", amount_usd=Decimal("400.00"), numerator_degraded=False,
        excluded_line_count=0, note=None,
    )
    customer_rows_before = compute_storage_slice(period, ["990020", "990021"], customer_metric_by_org, {}, bill_state)
    before_amounts = {r.org_id: r.amount_usd for r in customer_rows_before}

    upsert_org_warehouse_mapping(
        db_conn, OrgWarehouseMapping(org_id=65, warehouse_schema="trypropelai", verified_by="be-f-009"),
    )
    db_conn.commit()

    class _FakeSonicDB:
        def get_storage_bytes(self, schema):
            return 500

    informational = compute_storage_shared_infra_informational_records(
        db_conn, _FakeSonicDB(), period,
        customer_metric_by_org=customer_metric_by_org,
        storage_bill_state=bill_state, shared_bill_state=bill_state,
        informational_org_ids=["65"],
    )

    customer_rows_after = compute_storage_slice(period, ["990020", "990021"], customer_metric_by_org, {}, bill_state)
    after_amounts = {r.org_id: r.amount_usd for r in customer_rows_after}
    assert after_amounts == before_amounts
    assert all(r.org_id == 65 for r in informational)
    assert all(r.cost_type in ("infra_storage", "infra_shared") for r in informational)


def test_be_f_010_parallel_ai_and_e2b_block_independently_on_sonic_failures():
    """BE-F-010 -- Parallel.ai and E2B vendor_usage slices block independently on their own Sonic read failures."""
    from app.compute.vendor_usage import compute_vendor_usage_slices

    class _FakeSonicDB:
        def get_all_orgs(self):
            return [{"org_id": "1", "domain": "org1.example.com"}]

        def get_parallel_ai_task_counts(self, day_start, day_end):
            raise RuntimeError("Sonic read error")

        def get_e2b_sandbox_histories(self, org_ids):
            return {"1": []}

    rows = compute_vendor_usage_slices(_FakeSonicDB(), date(2026, 7, 10), ["1"])
    by_slice = {r.vendor_slice: r for r in rows}
    assert by_slice["parallel_ai"].state == "blocked"
    assert by_slice["e2b"].state == "computed"


@requires_db
def test_be_f_011_gaps_response_groups_blocked_by_reason_and_lists_degraded(db_conn):
    """BE-F-011 -- The gaps response groups every currently blocked row by reason and separately lists degraded rows."""
    from app.web.costs_api import fetch_gaps_response

    period = date(2026, 7, 1)
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, "
            "blocked_reason, pool_degraded, computed_at) VALUES "
            "(990030, 'infra_storage', NULL, %(p)s, 'blocked', NULL, 'reason A', false, now()), "
            "(990031, 'infra_shared', NULL, %(p)s, 'blocked', NULL, 'reason B', false, now()), "
            "(990032, 'infra_storage', NULL, %(p)s, 'computed', 10.00, NULL, true, now()), "
            "(990033, 'infra_shared', NULL, %(p)s, 'computed', 10.00, NULL, false, now())",
            {"p": period},
        )
    db_conn.commit()

    response = fetch_gaps_response(db_conn)

    reasons = {g["reason"] for g in response["blocked_by_reason"]}
    assert reasons == {"reason A", "reason B"}
    assert response["blocked_count"] == 2
    degraded_org_ids = {d["org_id"] for d in response["pool_degraded"]}
    assert degraded_org_ids == {"990032"}
    assert response["pool_degraded_count"] == 1


@requires_db
def test_be_f_012_llm_model_breakdown_lines_reconcile_to_cost_fact_total(db_conn):
    """BE-F-012 -- Per-model LLM breakdown lines reconcile to the vendor's cost_fact total for the same period."""
    from app.compute.llm_cost import compute_llm_cost_facts, persist_llm_model_lines
    from app.persistence.cost_fact import upsert_cost_facts
    from app.persistence.job_run import start_job_run
    from app.persistence.records import CostFactRecord

    from app.compute.langfuse_vendor_share import LangfuseDayVendorShare
    from tests.test_llm_cost import _FakeLangfuseVendorShare, _FakeVendorDayReport, _by_vendor

    day = date(2026, 7, 10)
    openai_report = _FakeVendorDayReport(
        vendor="openai", total_usd=Decimal("30.00"),
        by_model=(("gpt-4o", Decimal("30.00"), "admin_api_lineitem_besteffort"),),
    )
    anthropic_report = _FakeVendorDayReport(vendor="anthropic", total_usd=Decimal("0.00"), by_model=())
    langfuse = _FakeLangfuseVendorShare(
        LangfuseDayVendorShare(day=day, session_costs_by_vendor=_by_vendor(openai={"s1": 1.0}, anthropic={}))
    )

    result = compute_llm_cost_facts(
        in_scope_org_ids=["1"], period=day, run_id=None,
        vendor_day_report_fns={"anthropic": lambda p: anthropic_report, "openai": lambda p: openai_report},
        langfuse_vendor_share=langfuse, session_org_resolver=lambda ids: {"s1": "1"},
    )

    run_id = start_job_run(db_conn, trigger="manual", triggered_by="be-f-012", period=day, grain="day")
    records = [
        CostFactRecord(
            org_id=int(f.org_id), cost_type="llm", vendor_slice=f.vendor, period=f.period,
            state=f.state, amount_usd=f.amount_usd, method=f.method,
            proxy_metric=f.proxy_metric, proxy_share=f.proxy_share, blocked_reason=f.blocked_reason,
        )
        for f in result.cost_facts
    ]
    upsert_cost_facts(db_conn, run_id, records)
    persist_llm_model_lines(db_conn, run_id, day, result.model_lines_by_vendor)
    db_conn.commit()

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT COALESCE(SUM(amount_usd), 0) FROM llm_model_cost_line WHERE period = %s AND vendor = 'openai'",
            (day,),
        )
        (line_sum,) = cur.fetchone()
    assert abs(line_sum - openai_report.total_usd) <= Decimal("0.01")


def test_be_f_013_e2b_uptime_overlaps_and_clips_across_all_three_shapes():
    """BE-F-013 -- E2B uptime correctly overlaps and clips across all three confirmed sandbox_history entry shapes."""
    from app.compute.vendor_usage import resolve_e2b_uptime_hours

    day = date(2026, 7, 10)
    now = datetime(2026, 7, 10, 20, 0, tzinfo=timezone.utc)
    killed_entry = {
        "sandbox_id": "sbx-1", "started_at": "2026-07-10T02:00:00.000Z",
        "killed_at": "2026-07-10T05:00:00.000Z",
    }
    still_open_entry = {"sandbox_id": "sbx-2", "started_at": "2026-07-10T18:00:00.000Z"}
    sweep_marker = {"sandbox_id": None, "kill_reason": "session_inactive", "killed_at": "2026-07-10T12:00:00.000Z"}

    class _FakeSonicDB:
        def get_e2b_sandbox_histories(self, org_ids):
            return {"1": [[killed_entry, still_open_entry, sweep_marker]]}

    hours, reason = resolve_e2b_uptime_hours(_FakeSonicDB(), ["1"], day, now_fn=lambda: now)
    assert reason is None
    # killed: 3h (02:00-05:00), still-open: 2h (18:00-20:00 now), sweep: 0h
    assert hours["1"] == Decimal("5")


# ===========================================================================
# Integration Tests (BE-I-001 .. BE-I-010)
# ===========================================================================


@requires_db
def test_be_i_001_vendor_saas_batch_upserts_idempotently(db_conn):
    """BE-I-001 -- compute -> persistence: a vendor/SaaS batch upserts idempotently, never growing row count."""
    from app.persistence.cost_fact import upsert_cost_facts
    from app.persistence.job_run import start_job_run
    from app.persistence.records import CostFactRecord

    period = date(2026, 7, 1)

    def _batch(state):
        if state == "blocked":
            return [CostFactRecord(
                org_id=990040, cost_type="vendor_saas", vendor_slice="fathom", period=period,
                state="blocked", blocked_reason="no manual_bill_total entered",
            )]
        return [CostFactRecord(
            org_id=990040, cost_type="vendor_saas", vendor_slice="fathom", period=period,
            state="computed", amount_usd=Decimal("42.00"), method="word-count-share",
        )]

    run_id_1 = start_job_run(db_conn, trigger="manual", triggered_by="be-i-001", period=period)
    upsert_cost_facts(db_conn, run_id_1, _batch("blocked"))
    db_conn.commit()

    run_id_2 = start_job_run(db_conn, trigger="manual", triggered_by="be-i-001", period=period)
    stats = upsert_cost_facts(db_conn, run_id_2, _batch("computed"))
    db_conn.commit()

    assert stats["inserted"] == 0
    assert stats["updated"] == 1

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT count(*), state FROM cost_fact WHERE org_id = 990040 AND period = %s GROUP BY state",
            (period,),
        )
        rows = cur.fetchall()
    assert rows == [(1, "computed")]


@requires_db
def test_be_i_002_dry_run_and_real_run_of_warehouse_verification_agree(db_conn, monkeypatch, capsys):
    """BE-I-002 -- CLI -> verification -> persistence: dry-run and real run of warehouse verification agree."""
    import app.cli.verify_org_warehouse_map as cli
    from app.persistence.org_warehouse_map import GENUINE_F3_VERIFIED_BY, get_active_mapping
    from app.verification.org_warehouse_verification import SchemaFacts, SonicOrg

    org = SonicOrg(org_id=990050, domain="be-i-002-org", name="be-i-002", active=True)
    facts = {"be-i-002-org": SchemaFacts(exists_in_pg_namespace=True, table_count=5)}

    monkeypatch.setattr(cli, "fetch_sonic_orgs", lambda conn: [org])
    monkeypatch.setattr(cli, "fetch_pg_namespace_schemas", lambda conn: {"be-i-002-org"})
    monkeypatch.setattr(cli, "gather_schema_facts", lambda conn, candidates, ns: facts)
    monkeypatch.setattr(cli, "sonic_connection", lambda: _NoopConnCtx())
    # cli.run() calls app_conn.close() when it's done -- psycopg2 connections
    # don't allow monkeypatching `.close` directly (C-extension attribute),
    # so wrap the fixture's connection in a thin proxy whose close() is a
    # no-op, keeping our own `db_conn` fixture connection alive afterward.
    monkeypatch.setattr(cli, "get_connection", lambda dsn=None: _KeepAliveConnProxy(db_conn))

    exit_code = cli.run(app_dsn=None, dry_run=True)
    dry_run_output = capsys.readouterr().out
    assert exit_code == 0
    assert "be-i-002-org" in dry_run_output

    cli.run(app_dsn=None, dry_run=False)

    mapping = get_active_mapping(db_conn, 990050)
    assert mapping is not None
    assert mapping.warehouse_schema == "be-i-002-org"
    assert mapping.verified_by == GENUINE_F3_VERIFIED_BY
    assert "org 990050  -> be-i-002-org" in dry_run_output


class _KeepAliveConnProxy:
    """Delegates everything to the wrapped connection except `close()`, so a
    caller (here, the CLI under test) that closes "its" connection when done
    doesn't tear down the test fixture's own connection."""

    def __init__(self, real_conn):
        self._real_conn = real_conn

    def close(self):
        pass

    def __getattr__(self, name):
        return getattr(self._real_conn, name)


class _NoopConnCtx:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        raise AssertionError("stubbed sonic_connection should not be queried directly in BE-I-002")


@requires_db
def test_be_i_003_sc2_cli_exits_nonzero_and_names_missing_cell(db_conn, capsys):
    """BE-I-003 -- CLI -> verification: the SC2 coverage CLI exits non-zero and names every violation for a missing cell."""
    import app.cli.sc2_coverage_check as cli
    from app.compute.orchestrator import CATEGORY_SLICES
    from app.persistence.cost_fact import upsert_cost_facts
    from app.persistence.job_run import start_job_run
    from app.persistence.records import CostFactRecord

    period = date(2026, 7, 1)
    run_id = start_job_run(db_conn, trigger="manual", triggered_by="be-i-003", period=period)
    records = []
    for cost_type, slices in CATEGORY_SLICES.items():
        for slice_ in slices:
            if cost_type == "infra_storage" and slice_ is None:
                continue  # deliberately omit this one expected cell
            records.append(CostFactRecord(
                org_id=990060, cost_type=cost_type, vendor_slice=slice_, period=period,
                state="blocked", blocked_reason="not computed yet",
            ))
    upsert_cost_facts(db_conn, run_id, records)
    db_conn.commit()

    cli.fetch_in_scope_org_ids = lambda: [990060]
    exit_code = cli.run(period, APP_DATABASE_URL)
    out = capsys.readouterr().out

    assert exit_code == 1
    assert "missing cells" in out
    assert "990060" in out
    assert "infra_storage" in out


@requires_db
def test_be_i_004_llm_model_lines_replace_prior_runs_stale_rows(db_conn):
    """BE-I-004 -- compute -> persistence: LLM model-line breakdown replaces the prior run's stale rows."""
    from app.persistence.llm_model_cost_line import LLMModelCostLine, replace_period_vendor_lines

    period = date(2026, 7, 1)
    replace_period_vendor_lines(db_conn, None, period, "openai", [
        LLMModelCostLine(model="gpt-4o", amount_usd=Decimal("10.00"), method="admin_api_lineitem_besteffort"),
        LLMModelCostLine(model="gpt-4o-mini", amount_usd=Decimal("5.00"), method="admin_api_lineitem_besteffort"),
    ])
    replace_period_vendor_lines(db_conn, None, period, "anthropic", [
        LLMModelCostLine(model="claude-opus-4-8", amount_usd=Decimal("20.00"), method="admin_api_model"),
    ])
    db_conn.commit()

    replace_period_vendor_lines(db_conn, None, period, "openai", [
        LLMModelCostLine(model="gpt-4o", amount_usd=Decimal("8.00"), method="admin_api_lineitem_besteffort"),
    ])
    db_conn.commit()

    with db_conn.cursor() as cur:
        cur.execute("SELECT model FROM llm_model_cost_line WHERE period = %s AND vendor = 'openai'", (period,))
        openai_models = {r[0] for r in cur.fetchall()}
        cur.execute("SELECT model FROM llm_model_cost_line WHERE period = %s AND vendor = 'anthropic'", (period,))
        anthropic_models = {r[0] for r in cur.fetchall()}

    assert openai_models == {"gpt-4o"}
    assert anthropic_models == {"claude-opus-4-8"}


@requires_db
def test_be_i_005_job_run_records_failed_on_producer_failure(db_conn):
    """BE-I-005 -- job_run lifecycle: a producer failure mid-run is recorded as failed, never left stuck running."""
    from app.persistence.job_run import run_job

    period = date(2026, 7, 1)

    def _failing_producer(period, run_id):
        raise RuntimeError("producer boom")

    with pytest.raises(RuntimeError):
        run_job(db_conn, trigger="manual", triggered_by="be-i-005", period=period, produce_records=_failing_producer)

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT status, stats FROM job_run WHERE triggered_by = 'be-i-005' ORDER BY id DESC LIMIT 1"
        )
        status, stats = cur.fetchone()
        cur.execute("SELECT count(*) FROM cost_fact WHERE period = %s", (period,))
        (cost_fact_count,) = cur.fetchone()

    assert status == "failed"
    assert "producer boom" in stats["error"]
    assert cost_fact_count == 0


@requires_db
def test_be_i_006_reaper_reaps_per_grain_and_late_finish_loses_race(db_conn):
    """BE-I-006 -- job_run reaper: a stale running row is reaped per its own grain; a late finish loses the race safely."""
    from app.persistence.job_run import finish_job_run, reap_stale_running_runs

    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO job_run (trigger, triggered_by, period, grain, status, started_at) "
            "VALUES ('manual', 'be-i-006-day', %s, 'day', 'running', now() - interval '2 hours') RETURNING id",
            (date(2026, 7, 10),),
        )
        (day_run_id,) = cur.fetchone()
        cur.execute(
            "INSERT INTO job_run (trigger, triggered_by, period, grain, status, started_at) "
            "VALUES ('manual', 'be-i-006-month', %s, 'month', 'running', now() - interval '2 hours') RETURNING id",
            (date(2026, 7, 1),),
        )
        (month_run_id,) = cur.fetchone()
    db_conn.commit()

    reaped_ids = reap_stale_running_runs(db_conn)
    assert day_run_id in reaped_ids
    assert month_run_id not in reaped_ids

    applied = finish_job_run(db_conn, day_run_id, status="succeeded", stats={})
    assert applied is False

    with db_conn.cursor() as cur:
        cur.execute("SELECT status FROM job_run WHERE id = %s", (day_run_id,))
        (status,) = cur.fetchone()
    assert status == "failed"


@requires_db
def test_be_i_007_dispatched_refresh_rows_visible_via_costs_response(db_conn):
    """BE-I-007 -- web API -> persistence: a dispatched refresh's resulting rows become visible via the costs response."""
    from app.persistence.records import CostFactRecord
    from app.web import refresh as refresh_wiring
    from app.web.costs_api import fetch_costs_response
    from worker.scheduler import RecomputeScheduler

    period = date(2026, 7, 1)
    org_id = 990070

    def _produce(p, run_id):
        return [CostFactRecord(
            org_id=org_id, cost_type="infra_storage", period=p, state="computed",
            amount_usd=Decimal("77.00"), method="byte-share",
        )]

    scheduler = RecomputeScheduler(
        produce_records_factory=lambda: _produce,
        conn_factory=lambda: __import__("psycopg2").connect(APP_DATABASE_URL),
    )
    try:
        body = refresh_wiring.dispatch_and_summarize(
            scheduler, period=period, triggered_by="be-i-007", peek_seconds=5.0,
        )
    finally:
        scheduler.shutdown(wait=True)

    assert body["status"] == "accepted"
    assert body["run_id"] is not None

    response = fetch_costs_response(db_conn, from_param="2026-07-01", to_param="2026-07-01")
    assert str(org_id) in [o["org_id"] for o in response["orgs"]]


def test_be_i_008_domain_r5_exclusion_propagates_end_to_end_to_pool_compute():
    """BE-I-008 -- Sonic adapters -> compute: the domain-based R5 exclusion propagates end to end to pool computation."""
    from app.compute.org_scope import resolve_in_scope_org_ids
    from app.compute.vendor_saas import compute_fathom_slice

    class _FakeSonicDB:
        def get_all_orgs(self):
            return [
                {"org_id": "4", "domain": "trypropelai"},
                {"org_id": "9001", "domain": "propelbz"},
                {"org_id": "52", "domain": "tryedencom"},
            ]

    all_org_ids = ["4", "9001", "52"]
    in_scope = resolve_in_scope_org_ids(_FakeSonicDB())
    assert in_scope == ["52"]

    org_words = {"4": Decimal("1000"), "9001": Decimal("1000"), "52": Decimal("500")}
    rows = compute_fathom_slice(date(2026, 7, 1), in_scope, org_words, ("computed", Decimal("100.00")))
    assert {r.org_id for r in rows} == {"52"}
    assert rows[0].amount_usd == Decimal("100.00")  # entire bill, since excluded orgs never enter the pool


@requires_db
def test_be_i_009_manual_bill_total_cli_entry_picked_up_by_next_compute_call(db_conn):
    """BE-I-009 -- manual_bill_total CLI -> compute: a total entered offline is picked up by the very next compute call."""
    from app.cli.manual_bill_total import upsert_manual_bill_total
    from app.compute.manual_totals import resolve_category_total
    from app.compute.storage_shared_infra import compute_storage_slice

    period = date(2026, 7, 1)
    metric_by_org = {"1": Decimal("100"), "2": Decimal("300")}

    bill_state = resolve_category_total(db_conn, "infra_storage", None, period)
    rows = compute_storage_slice(period, ["1", "2"], metric_by_org, {}, bill_state)
    assert all(r.state == "blocked" for r in rows)

    upsert_manual_bill_total(
        db_conn, cost_type="infra_storage", vendor_slice=None, period=period,
        amount_usd=Decimal("400.00"), entered_by="finops@example.com", source="be-i-009",
    )
    bill_state = resolve_category_total(db_conn, "infra_storage", None, period)
    rows = compute_storage_slice(period, ["1", "2"], metric_by_org, {}, bill_state)
    assert all(r.state == "computed" for r in rows)
    assert sum(r.amount_usd for r in rows) == Decimal("400.00")


def test_be_i_010_azure_degraded_numerator_propagates_pool_degraded():
    """BE-I-010 -- compute -> compute: an Azure-sourced degraded numerator propagates pool_degraded onto facts."""
    from app.compute.azure_infra_cost import BucketBillState
    from app.compute.storage_shared_infra import compute_storage_slice

    degraded_bill_state = BucketBillState(
        outcome="computed", amount_usd=Decimal("500.00"), numerator_degraded=True,
        excluded_line_count=1, note="1 unavailable Azure resource line excluded",
    )
    metric_by_org = {"1": Decimal("100"), "2": Decimal("200")}  # fully-measurable denominator

    rows = compute_storage_slice(date(2026, 7, 10), ["1", "2"], metric_by_org, {}, degraded_bill_state)

    assert all(r.state == "computed" for r in rows)
    assert all(r.pool_degraded is True for r in rows)
