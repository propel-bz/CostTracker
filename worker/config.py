"""Environment/secret loading for the worker.

Constitution rule 2: secrets never get committed. Every credential this
worker uses (Sonic DSN, Langfuse, Fathom, Notion) loads from process
environment variables or a local `.env` file only -- nothing is hardcoded
here, and nothing in this module logs a raw secret value.

`.env` loading mirrors poc_org_cost_allocation.py's own `load_dotenv()` so
the local-dev convention stays identical between the PoC and the worker,
without adding a python-dotenv dependency.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

# Bounded statement_timeout applied to every Sonic prod read (plan.md I1:
# "Use a read-only role + short statement_timeout"). Overridable via
# SONIC_STATEMENT_TIMEOUT_MS for environments that need a different bound,
# but a run always has *some* bound -- never unlimited.
DEFAULT_STATEMENT_TIMEOUT_MS = 30_000  # 30s

# T7/F4 AC4 (RK7): default location of the on-disk per-period vendor
# word-count cache (sonic_source_adapters.FileVendorWordcountCache).
# CWD-relative, matching load_dotenv()'s existing ".env" convention below --
# both assume the worker is launched from the repo root. Overridable via
# VENDOR_WORDCOUNT_CACHE_PATH for deployments that need a different location
# (e.g. a persistent volume distinct from the checkout).
DEFAULT_VENDOR_WORDCOUNT_CACHE_PATH = ".cache/vendor_wordcount_cache.json"


class MissingSonicCredentialError(RuntimeError):
    """Raised when no Sonic DSN is available from env/.env.

    Deliberately distinct from a connection failure: this means the
    developer/operator has not configured a credential at all, not that
    Sonic prod was unreachable.
    """


def load_dotenv(path: str | Path = ".env") -> None:
    """Load KEY=VALUE pairs from `path` into os.environ.

    Real environment variables already set always win (this never
    overwrites an existing os.environ key) -- matching
    poc_org_cost_allocation.py's precedence so behavior is consistent
    across the PoC and the worker. Silently no-ops if `path` doesn't exist;
    this is a local-dev convenience, not a requirement (env vars alone are
    sufficient in any deployed environment).
    """
    p = Path(path)
    if not p.is_file():
        return
    for raw_line in p.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if key and key not in os.environ:
            os.environ[key] = value


def get_sonic_dsn() -> tuple[str, bool]:
    """Return (dsn, is_replica) for the Sonic prod connection.

    Prefers SONIC_DATABASE_REPLICA_URL -- a read replica of Sonic prod, if
    one is configured (plan.md I1: "prefer a read replica if one exists").
    Falls back to SONIC_DATABASE_URL (the primary) otherwise. Both come
    exclusively from process env / `.env`; raises if neither is set rather
    than silently returning an empty/placeholder DSN.
    """
    load_dotenv()
    replica = os.environ.get("SONIC_DATABASE_REPLICA_URL", "").strip()
    if replica:
        return replica, True
    primary = os.environ.get("SONIC_DATABASE_URL", "").strip()
    if primary:
        return primary, False
    raise MissingSonicCredentialError(
        "Neither SONIC_DATABASE_REPLICA_URL nor SONIC_DATABASE_URL is set in "
        "the environment or .env. Sonic prod credentials must come from "
        "env/.env only (constitution rule 2) -- see .env.example."
    )


def get_statement_timeout_ms() -> int:
    """Bounded statement_timeout, in milliseconds, for the Sonic connection.

    Reads SONIC_STATEMENT_TIMEOUT_MS if set to a positive integer;
    otherwise DEFAULT_STATEMENT_TIMEOUT_MS. Never returns 0/negative
    (which Postgres treats as "disabled") -- an invalid override falls back
    to the default rather than silently removing the bound.
    """
    load_dotenv()
    raw = os.environ.get("SONIC_STATEMENT_TIMEOUT_MS", "").strip()
    if not raw:
        return DEFAULT_STATEMENT_TIMEOUT_MS
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_STATEMENT_TIMEOUT_MS
    return value if value > 0 else DEFAULT_STATEMENT_TIMEOUT_MS


# C10 (ADR-0018 SS4 / ADR-0023 SS4): the zombie-`running` job_run reaper's
# staleness bound, in HOURS. Sized for a SINGLE-MONTH run (ADR-0023 SS4 --
# correcting the earlier tasks.md "(1+N)x multi-month" sizing; each
# `job_run` in ADR-0023's sweep is single-period). RK7's worst-case Notion
# crawl is ~2.5-3.5h (mitigated by F4's per-period cache); 5h gives
# ~1.4-2x margin over that 3.5h ceiling. V3 is not built yet, so there is
# no real observed `job_run` duration distribution to size against -- this
# is a reasoned, conservative starting point, NOT tuned from live data.
# CONFIGURABLE via JOB_RUN_MAX_AGE_HOURS (env/.env); re-tune once V3 has
# real per-run durations.
#
# Lives here (not app/persistence/job_run.py, the reaper's primary owner)
# because BOTH the worker-side reaper (app.persistence.job_run.
# reap_stale_running_runs, called by worker/scheduler.py's enqueue_run) and
# the web-side read-time reap (app/web/costs_api.py's fetch_job_status_
# response, re-implemented locally with raw SQL -- see that module's own
# comment -- because app/web is deliberately forbidden from importing
# app.persistence, tests/test_web_skeleton.py::
# test_web_package_imports_nothing_from_persistence_or_db_layer) must agree
# on the SAME staleness bound without either layer importing the other's.
# `worker.config` is already a dependency of both (job_run.py imports
# `load_dotenv` from here; app/web/config.py already imports from here too),
# so this is the one shared place both can read it from.
DEFAULT_JOB_RUN_MAX_AGE_HOURS = 5.0


def get_job_run_max_age_hours() -> float:
    """Resolve MAX_RUN_AGE, in hours (C10 AC1). Reads JOB_RUN_MAX_AGE_HOURS
    if set to a valid positive number; otherwise DEFAULT_JOB_RUN_MAX_AGE_
    HOURS. An invalid or non-positive override falls back to the default
    rather than disabling the reaper -- 0/negative would make every
    `running` row "immediately stale," a misconfiguration, not a legitimate
    tightening, refused the same way this module's other bounded env-var
    getters (e.g. `get_statement_timeout_ms`) refuse an invalid override
    rather than silently removing their own bound. Returns a plain float
    (not a `datetime.timedelta`) so this module stays free of any
    persistence-layer-flavored dependency; each caller converts it to
    whatever its own DB driver needs.
    """
    load_dotenv()
    raw = os.environ.get("JOB_RUN_MAX_AGE_HOURS", "").strip()
    if not raw:
        return DEFAULT_JOB_RUN_MAX_AGE_HOURS
    try:
        hours = float(raw)
    except ValueError:
        return DEFAULT_JOB_RUN_MAX_AGE_HOURS
    return hours if hours > 0 else DEFAULT_JOB_RUN_MAX_AGE_HOURS


# ADR-0021 SS2 / ADR-0023 SS1 (C13 AC1/AC5): width of the trailing-window
# sweep's BACKFILL half, in whole CLOSED months immediately preceding the
# current month. A scheduled tick recomputes `1 + RECOMPUTE_BACKFILL_MONTHS`
# periods total (the backfill months PLUS the current month). Default 2 --
# "covers the realistic bill lands in the days/weeks after month close
# window" (ADR-0021 SS2) -- not yet tuned from live data (no V3 soak exists);
# re-tune from V3's soak + observed Langfuse retention (ADR-0021
# Consequences) via the env override below, no code change required.
# CONFIGURABLE via RECOMPUTE_BACKFILL_MONTHS (env/.env). Lives here (not
# worker/scheduler.py) for the same reason DEFAULT_JOB_RUN_MAX_AGE_HOURS
# lives here and not in app/persistence/job_run.py: this is the one shared,
# `app.persistence`-free location both worker/scheduler.py's sweep (C13) and
# a FUTURE W3 `POST /api/refresh` handler (which must validate its own
# `period` against this SAME window, ADR-0021 SS3/C13 AC5) can read from
# without either layer importing the other's module.
DEFAULT_RECOMPUTE_BACKFILL_MONTHS = 2


def get_recompute_backfill_months() -> int:
    """Resolve RECOMPUTE_BACKFILL_MONTHS (C13 AC1/AC5). Reads
    RECOMPUTE_BACKFILL_MONTHS from env/.env if set to a valid non-negative
    integer; otherwise DEFAULT_RECOMPUTE_BACKFILL_MONTHS. A negative or
    non-integer override falls back to the default rather than silently
    producing a nonsensical negative-width window -- matching this module's
    other bounded env-var getters (`get_statement_timeout_ms`,
    `get_job_run_max_age_hours`). `0` is a valid, if degenerate, override
    (current-month-only sweep) and is honored as-is -- it is not an
    "invalid" value the way a negative width is.
    """
    load_dotenv()
    raw = os.environ.get("RECOMPUTE_BACKFILL_MONTHS", "").strip()
    if not raw:
        return DEFAULT_RECOMPUTE_BACKFILL_MONTHS
    try:
        months = int(raw)
    except ValueError:
        return DEFAULT_RECOMPUTE_BACKFILL_MONTHS
    return months if months >= 0 else DEFAULT_RECOMPUTE_BACKFILL_MONTHS


def get_vendor_wordcount_cache_path() -> str:
    """Path to the on-disk per-period vendor word-count cache (T7/F4 AC4,
    RK7). Reads VENDOR_WORDCOUNT_CACHE_PATH if set; otherwise
    DEFAULT_VENDOR_WORDCOUNT_CACHE_PATH. This is deliberately a flat file,
    not a table in the app-owned Postgres datastore: F4 depends only on F2
    (not F1), so the source-adapter layer must not require the app
    datastore's migrations to exist in order to function.
    """
    load_dotenv()
    raw = os.environ.get("VENDOR_WORDCOUNT_CACHE_PATH", "").strip()
    return raw if raw else DEFAULT_VENDOR_WORDCOUNT_CACHE_PATH


# AF1 (spec 002 R7/R8/R12; plan.md C2): Azure/Databricks getters for the
# live Azure cost source (app.compute.azure_infra_cost, built in AC1).
# Mirrors this module's existing convention exactly: raise-on-missing for
# a REQUIRED credential (get_sonic_dsn's MissingSonicCredentialError),
# default-fallback for an OPTIONAL one (get_statement_timeout_ms et al).


class MissingAzureCredentialError(RuntimeError):
    """Raised when no Azure subscription id is available from env/.env.

    Mirrors MissingSonicCredentialError: this means the operator has not
    configured AZURE_SUBSCRIPTION_ID at all, not that the Azure API was
    unreachable. `AzureInfraCostSource`/`AzureBucketReportProvider` (AC1)
    raise this at construction/first use so all three Azure-sourced
    buckets Block (R7), mirroring a missing FATHOM_API_KEY/NOTION_API_KEY
    today.
    """


def get_azure_subscription_id() -> str:
    """Return the Azure subscription id the Azure cost source queries.

    REQUIRED (R7): the POC "refuses to guess a subscription id", and so
    does this getter -- raises MissingAzureCredentialError rather than
    ever returning an empty/placeholder id when AZURE_SUBSCRIPTION_ID is
    unset in the environment or `.env`.
    """
    load_dotenv()
    subscription_id = os.environ.get("AZURE_SUBSCRIPTION_ID", "").strip()
    if subscription_id:
        return subscription_id
    raise MissingAzureCredentialError(
        "AZURE_SUBSCRIPTION_ID is not set in the environment or .env. "
        "Azure credentials must come from env/.env only (constitution "
        "rule 2) -- see .env.example."
    )


def get_azure_tenant_id() -> str:
    """Optional service-principal credential -- one of a trio together
    with get_azure_client_id/get_azure_client_secret. Returns "" when
    unset: azure-identity's DefaultAzureCredential falls back to an
    existing `az login` session when all three are blank, so the trio's
    absence is not a construction failure (unlike get_azure_subscription_
    id) -- it surfaces later, at report time, as an auth error if no
    `az login` session exists either.
    """
    load_dotenv()
    return os.environ.get("AZURE_TENANT_ID", "").strip()


def get_azure_client_id() -> str:
    """See get_azure_tenant_id -- same optional service-principal group."""
    load_dotenv()
    return os.environ.get("AZURE_CLIENT_ID", "").strip()


def get_azure_client_secret() -> str:
    """See get_azure_tenant_id -- same optional service-principal group.
    This getter returns the raw secret value to its caller (as every
    credential getter in this module does) but never itself prints/logs
    it (constitution rule 2).
    """
    load_dotenv()
    return os.environ.get("AZURE_CLIENT_SECRET", "").strip()


def get_azure_resource_group_filter() -> Optional[list[str]]:
    """Optional comma-separated AZURE_RESOURCE_GROUP_FILTER, parsed to a
    list of resource group names; None if unset. R8: the automated worker
    leaves this unset, which means whole-subscription scan -- None (not
    an empty list) is the "no filter" signal AC1 passes straight through
    as `build_live_report`'s own `resource_groups=None` convention.
    """
    load_dotenv()
    raw = os.environ.get("AZURE_RESOURCE_GROUP_FILTER", "").strip()
    if not raw:
        return None
    groups = [group.strip() for group in raw.split(",") if group.strip()]
    return groups if groups else None


def get_databricks_host() -> str:
    """Optional, paired with get_databricks_token -- both REQUIRED
    together for the Databricks DBU-consumption line to price (R9 keeps
    DBU->$ conversion itself out of scope; this getter's job is only to
    exist so AC1 can detect the pair's presence/absence). Returns "" when
    unset -- unset means the Databricks line stays `unavailable`, not a
    raise, since the other two Azure buckets must still be able to
    compute.
    """
    load_dotenv()
    return os.environ.get("DATABRICKS_HOST", "").strip()


def get_databricks_token() -> str:
    """See get_databricks_host -- same optional pair. Never logged
    (constitution rule 2)."""
    load_dotenv()
    return os.environ.get("DATABRICKS_TOKEN", "").strip()


# BF1 (spec 003 R9/R10/R12; plan.md C1; ADR-0031 SS5/SS6, ADR-0032 SS5): LLM
# Admin-key getters + day-grain tunables for the daily llm/infra_storage/
# infra_shared/data_pipeline categories. Mirrors this module's existing
# raise-on-missing (REQUIRED credential) / default-fallback (OPTIONAL,
# bounded tunable) conventions exactly -- see get_azure_subscription_id and
# get_recompute_backfill_months/get_job_run_max_age_hours respectively.
# get_recompute_backfill_months() and get_job_run_max_age_hours() themselves
# are UNCHANGED -- they remain the vendor_saas monthly-grain bounds; the two
# new getters below are the day-grain analogues, not replacements.


class MissingLLMAdminCredentialError(RuntimeError):
    """Raised when no OpenAI/Anthropic Admin Cost API key is available from
    env/.env.

    Mirrors MissingAzureCredentialError/MissingSonicCredentialError: this
    means the operator has not configured the vendor's Admin API credential
    at all, not that the vendor's API was unreachable.
    `AnthropicCostSource`/`OpenAICostSource` (BC1/BC2) raise this at
    construction so that vendor's `llm` slice Blocks for the day (R12)
    without blocking the other vendor's slice.
    """


def get_openai_admin_api_key() -> str:
    """Return the OpenAI Admin Cost API key (R9).

    REQUIRED per vendor, mirroring get_azure_subscription_id: raises
    MissingLLMAdminCredentialError rather than ever returning an empty/
    placeholder key when OPENAI_ADMIN_API_KEY is unset in the environment
    or `.env`. A missing key Blocks only OpenAI's `llm` slice for the day
    (R12) -- it must never be silently substituted or defaulted.
    """
    load_dotenv()
    api_key = os.environ.get("OPENAI_ADMIN_API_KEY", "").strip()
    if api_key:
        return api_key
    raise MissingLLMAdminCredentialError(
        "OPENAI_ADMIN_API_KEY is not set in the environment or .env. LLM "
        "Admin API credentials must come from env/.env only (constitution "
        "rule 2) -- see .env.example."
    )


def get_anthropic_admin_api_key() -> str:
    """Return the Anthropic Admin Cost API key (R10).

    REQUIRED per vendor -- see get_openai_admin_api_key. A missing key
    Blocks only Anthropic's `llm` slice for the day (R12), leaving OpenAI's
    slice unaffected.
    """
    load_dotenv()
    api_key = os.environ.get("ANTHROPIC_ADMIN_API_KEY", "").strip()
    if api_key:
        return api_key
    raise MissingLLMAdminCredentialError(
        "ANTHROPIC_ADMIN_API_KEY is not set in the environment or .env. "
        "LLM Admin API credentials must come from env/.env only "
        "(constitution rule 2) -- see .env.example."
    )


# ADR-0031 SS6: day-grain analogue of RECOMPUTE_BACKFILL_MONTHS, for the
# daily sweep covering llm/infra_storage/infra_shared/data_pipeline only.
# get_recompute_backfill_months() (=2 months) stays in force, UNCHANGED,
# for the vendor_saas monthly sweep. Default 2 (days): the vendor Admin
# APIs restate a day's cost for at most ~24-48h after close, and the daily
# Azure scan is expensive per day (plan RK-D1), so a wide day window
# multiplies that cost per tick (OQ-B4).
DEFAULT_DAILY_RECOMPUTE_BACKFILL_DAYS = 2


def get_daily_recompute_backfill_days() -> int:
    """Resolve the daily sweep's trailing BACKFILL width, in whole days
    (ADR-0031 SS6, OQ-B4). Reads DAILY_RECOMPUTE_BACKFILL_DAYS from
    env/.env if set to a valid non-negative integer; otherwise
    DEFAULT_DAILY_RECOMPUTE_BACKFILL_DAYS. A negative or non-integer
    override falls back to the default rather than silently producing a
    nonsensical negative-width window -- matching get_recompute_backfill_
    months's exact fallback discipline. `0` is a valid, if degenerate,
    override (current-day-only sweep) and is honored as-is, the same way
    `0` is a valid RECOMPUTE_BACKFILL_MONTHS override.
    """
    load_dotenv()
    raw = os.environ.get("DAILY_RECOMPUTE_BACKFILL_DAYS", "").strip()
    if not raw:
        return DEFAULT_DAILY_RECOMPUTE_BACKFILL_DAYS
    try:
        days = int(raw)
    except ValueError:
        return DEFAULT_DAILY_RECOMPUTE_BACKFILL_DAYS
    return days if days >= 0 else DEFAULT_DAILY_RECOMPUTE_BACKFILL_DAYS


# ADR-0031 SS5: day-grain analogue of JOB_RUN_MAX_AGE_HOURS, sized for a
# `grain='day'` job_run's much shorter worst-case duration (a few vendor/
# Langfuse calls, or one Azure single-day scan, plan RK-D1) than a
# `vendor_saas` monthly run's Notion crawl. get_job_run_max_age_hours()
# (=5h) stays in force, UNCHANGED, as the grain='month' bound. Default 1.0h
# (OQ-B4).
DEFAULT_DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS = 1.0


def get_day_grain_job_run_max_age_hours() -> float:
    """Resolve the day-grain reaper's MAX_RUN_AGE, in hours (ADR-0031 SS5,
    OQ-B4). Reads DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS from env/.env if set to a
    valid positive number; otherwise DEFAULT_DAY_GRAIN_JOB_RUN_MAX_AGE_
    HOURS. An invalid or non-positive override falls back to the default
    rather than disabling the reaper for `grain='day'` rows -- matching
    get_job_run_max_age_hours's exact fallback discipline. Returns a plain
    float (not a `datetime.timedelta`), for the same driver-agnostic reason
    get_job_run_max_age_hours does.
    """
    load_dotenv()
    raw = os.environ.get("DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS", "").strip()
    if not raw:
        return DEFAULT_DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS
    try:
        hours = float(raw)
    except ValueError:
        return DEFAULT_DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS
    return hours if hours > 0 else DEFAULT_DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS
