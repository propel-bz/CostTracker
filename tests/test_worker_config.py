"""T6 AC2 -- credential loading is env/.env-only, with replica-over-primary
precedence (plan.md I1) and a bounded, overridable statement_timeout."""

import pytest

from worker import config


def _clear_sonic_env(monkeypatch):
    monkeypatch.delenv("SONIC_DATABASE_URL", raising=False)
    monkeypatch.delenv("SONIC_DATABASE_REPLICA_URL", raising=False)
    monkeypatch.delenv("SONIC_STATEMENT_TIMEOUT_MS", raising=False)
    # Isolate from any real .env in the repo root during unit tests.
    monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)


def test_get_sonic_dsn_prefers_replica_over_primary(monkeypatch):
    _clear_sonic_env(monkeypatch)
    monkeypatch.setenv("SONIC_DATABASE_URL", "postgresql://primary/db")
    monkeypatch.setenv("SONIC_DATABASE_REPLICA_URL", "postgresql://replica/db")
    dsn, is_replica = config.get_sonic_dsn()
    assert dsn == "postgresql://replica/db"
    assert is_replica is True


def test_get_sonic_dsn_falls_back_to_primary_when_no_replica(monkeypatch):
    _clear_sonic_env(monkeypatch)
    monkeypatch.setenv("SONIC_DATABASE_URL", "postgresql://primary/db")
    dsn, is_replica = config.get_sonic_dsn()
    assert dsn == "postgresql://primary/db"
    assert is_replica is False


def test_get_sonic_dsn_raises_when_neither_configured(monkeypatch):
    _clear_sonic_env(monkeypatch)
    with pytest.raises(config.MissingSonicCredentialError):
        config.get_sonic_dsn()


def test_statement_timeout_defaults_when_unset(monkeypatch):
    _clear_sonic_env(monkeypatch)
    assert config.get_statement_timeout_ms() == config.DEFAULT_STATEMENT_TIMEOUT_MS


def test_statement_timeout_honors_override(monkeypatch):
    _clear_sonic_env(monkeypatch)
    monkeypatch.setenv("SONIC_STATEMENT_TIMEOUT_MS", "5000")
    assert config.get_statement_timeout_ms() == 5000


def test_statement_timeout_falls_back_on_invalid_value(monkeypatch):
    _clear_sonic_env(monkeypatch)
    monkeypatch.setenv("SONIC_STATEMENT_TIMEOUT_MS", "not-a-number")
    assert config.get_statement_timeout_ms() == config.DEFAULT_STATEMENT_TIMEOUT_MS


def test_statement_timeout_rejects_non_positive_override(monkeypatch):
    _clear_sonic_env(monkeypatch)
    monkeypatch.setenv("SONIC_STATEMENT_TIMEOUT_MS", "0")
    assert config.get_statement_timeout_ms() == config.DEFAULT_STATEMENT_TIMEOUT_MS


def test_vendor_wordcount_cache_path_defaults_when_unset(monkeypatch):
    """T7 / F4 AC4 (RK7)."""
    monkeypatch.delenv("VENDOR_WORDCOUNT_CACHE_PATH", raising=False)
    monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)
    assert config.get_vendor_wordcount_cache_path() == config.DEFAULT_VENDOR_WORDCOUNT_CACHE_PATH


def test_vendor_wordcount_cache_path_honors_override(monkeypatch):
    monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)
    monkeypatch.setenv("VENDOR_WORDCOUNT_CACHE_PATH", "/tmp/custom_vendor_cache.json")
    assert config.get_vendor_wordcount_cache_path() == "/tmp/custom_vendor_cache.json"


def _clear_job_run_max_age_env(monkeypatch):
    monkeypatch.delenv("JOB_RUN_MAX_AGE_HOURS", raising=False)
    monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)


def test_job_run_max_age_hours_defaults_when_unset(monkeypatch):
    """C10 AC1: MAX_RUN_AGE is CONFIGURABLE but has a conservative default
    when JOB_RUN_MAX_AGE_HOURS is not set."""
    _clear_job_run_max_age_env(monkeypatch)
    assert config.get_job_run_max_age_hours() == config.DEFAULT_JOB_RUN_MAX_AGE_HOURS


def test_job_run_max_age_hours_honors_override(monkeypatch):
    _clear_job_run_max_age_env(monkeypatch)
    monkeypatch.setenv("JOB_RUN_MAX_AGE_HOURS", "8")
    assert config.get_job_run_max_age_hours() == 8.0


def test_job_run_max_age_hours_accepts_fractional_override(monkeypatch):
    _clear_job_run_max_age_env(monkeypatch)
    monkeypatch.setenv("JOB_RUN_MAX_AGE_HOURS", "2.5")
    assert config.get_job_run_max_age_hours() == 2.5


def test_job_run_max_age_hours_falls_back_on_invalid_value(monkeypatch):
    _clear_job_run_max_age_env(monkeypatch)
    monkeypatch.setenv("JOB_RUN_MAX_AGE_HOURS", "not-a-number")
    assert config.get_job_run_max_age_hours() == config.DEFAULT_JOB_RUN_MAX_AGE_HOURS


def test_job_run_max_age_hours_rejects_non_positive_override(monkeypatch):
    """0/negative would make every `running` row 'immediately stale' -- a
    misconfiguration the reaper must refuse, not silently honor."""
    _clear_job_run_max_age_env(monkeypatch)
    monkeypatch.setenv("JOB_RUN_MAX_AGE_HOURS", "0")
    assert config.get_job_run_max_age_hours() == config.DEFAULT_JOB_RUN_MAX_AGE_HOURS
    monkeypatch.setenv("JOB_RUN_MAX_AGE_HOURS", "-3")
    assert config.get_job_run_max_age_hours() == config.DEFAULT_JOB_RUN_MAX_AGE_HOURS


# --- C13 AC1/AC5: RECOMPUTE_BACKFILL_MONTHS -----------------------------


def _clear_recompute_backfill_months_env(monkeypatch):
    monkeypatch.delenv("RECOMPUTE_BACKFILL_MONTHS", raising=False)
    monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)


def test_recompute_backfill_months_defaults_to_two_when_unset(monkeypatch):
    """C13 AC1 (ADR-0021 SS2): default width is 2 trailing closed months."""
    _clear_recompute_backfill_months_env(monkeypatch)
    assert config.get_recompute_backfill_months() == 2
    assert config.DEFAULT_RECOMPUTE_BACKFILL_MONTHS == 2


def test_recompute_backfill_months_honors_override(monkeypatch):
    _clear_recompute_backfill_months_env(monkeypatch)
    monkeypatch.setenv("RECOMPUTE_BACKFILL_MONTHS", "5")
    assert config.get_recompute_backfill_months() == 5


def test_recompute_backfill_months_zero_is_a_valid_override(monkeypatch):
    """0 is degenerate (current-month-only sweep) but not invalid -- unlike
    JOB_RUN_MAX_AGE_HOURS's 0, which IS refused (that 0 means 'immediately
    stale', a real misconfiguration; this 0 just means 'no backfill')."""
    _clear_recompute_backfill_months_env(monkeypatch)
    monkeypatch.setenv("RECOMPUTE_BACKFILL_MONTHS", "0")
    assert config.get_recompute_backfill_months() == 0


def test_recompute_backfill_months_falls_back_on_invalid_value(monkeypatch):
    _clear_recompute_backfill_months_env(monkeypatch)
    monkeypatch.setenv("RECOMPUTE_BACKFILL_MONTHS", "not-a-number")
    assert config.get_recompute_backfill_months() == config.DEFAULT_RECOMPUTE_BACKFILL_MONTHS


def test_recompute_backfill_months_rejects_negative_override(monkeypatch):
    _clear_recompute_backfill_months_env(monkeypatch)
    monkeypatch.setenv("RECOMPUTE_BACKFILL_MONTHS", "-1")
    assert config.get_recompute_backfill_months() == config.DEFAULT_RECOMPUTE_BACKFILL_MONTHS


def test_c13_ac6_max_run_age_stays_single_month_sized_not_multiplied_by_backfill_width(monkeypatch):
    """C13 AC6 (ADR-0023 SS4): confirm -- do NOT change -- that C10's
    MAX_RUN_AGE default is sized for a SINGLE month's worst-case duration,
    not `(1 + RECOMPUTE_BACKFILL_MONTHS) x` a multi-month run (ADR-0021's
    original, since-corrected consequence). RK7's worst-case single-month
    Notion crawl is ~2.5-3.5h; DEFAULT_JOB_RUN_MAX_AGE_HOURS=5.0 gives
    ~1.4-2x margin over THAT ceiling. If it had instead been sized per
    ADR-0021's superseded '(1+N)x' reading, it would be >= 3 x 3.5h = 10.5h
    for the default backfill width of 2 -- this asserts it is NOT that."""
    _clear_job_run_max_age_env(monkeypatch)
    _clear_recompute_backfill_months_env(monkeypatch)
    single_month_worst_case_hours = 3.5
    multi_month_reading_floor_hours = (
        1 + config.DEFAULT_RECOMPUTE_BACKFILL_MONTHS
    ) * single_month_worst_case_hours
    assert config.DEFAULT_JOB_RUN_MAX_AGE_HOURS < multi_month_reading_floor_hours
    assert config.DEFAULT_JOB_RUN_MAX_AGE_HOURS >= single_month_worst_case_hours


# --- AF1 (spec 002 R7/R8/R12; plan.md C2): Azure/Databricks getters ------


def _clear_azure_env(monkeypatch):
    for key in (
        "AZURE_SUBSCRIPTION_ID",
        "AZURE_TENANT_ID",
        "AZURE_CLIENT_ID",
        "AZURE_CLIENT_SECRET",
        "AZURE_RESOURCE_GROUP_FILTER",
        "DATABRICKS_HOST",
        "DATABRICKS_TOKEN",
    ):
        monkeypatch.delenv(key, raising=False)
    # Isolate from any real .env in the repo root during unit tests.
    monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)


def test_get_azure_subscription_id_raises_when_unset(monkeypatch):
    _clear_azure_env(monkeypatch)
    with pytest.raises(config.MissingAzureCredentialError):
        config.get_azure_subscription_id()


def test_get_azure_subscription_id_returns_value_when_set(monkeypatch):
    _clear_azure_env(monkeypatch)
    monkeypatch.setenv("AZURE_SUBSCRIPTION_ID", "sub-1234")
    assert config.get_azure_subscription_id() == "sub-1234"


def test_get_azure_subscription_id_never_returns_placeholder_for_blank_value(monkeypatch):
    """A whitespace-only value must still raise, not return an empty id."""
    _clear_azure_env(monkeypatch)
    monkeypatch.setenv("AZURE_SUBSCRIPTION_ID", "   ")
    with pytest.raises(config.MissingAzureCredentialError):
        config.get_azure_subscription_id()


def test_missing_azure_credential_error_mirrors_missing_sonic_credential_error():
    """AF1 AC1: MissingAzureCredentialError is a distinct RuntimeError
    subclass mirroring MissingSonicCredentialError's shape."""
    assert issubclass(config.MissingAzureCredentialError, RuntimeError)
    assert config.MissingAzureCredentialError is not config.MissingSonicCredentialError


@pytest.mark.parametrize(
    "getter_name,env_var",
    [
        ("get_azure_tenant_id", "AZURE_TENANT_ID"),
        ("get_azure_client_id", "AZURE_CLIENT_ID"),
        ("get_azure_client_secret", "AZURE_CLIENT_SECRET"),
        ("get_databricks_host", "DATABRICKS_HOST"),
        ("get_databricks_token", "DATABRICKS_TOKEN"),
    ],
)
def test_optional_azure_databricks_getters_default_to_empty_string(
    monkeypatch, getter_name, env_var
):
    _clear_azure_env(monkeypatch)
    getter = getattr(config, getter_name)
    assert getter() == ""


@pytest.mark.parametrize(
    "getter_name,env_var",
    [
        ("get_azure_tenant_id", "AZURE_TENANT_ID"),
        ("get_azure_client_id", "AZURE_CLIENT_ID"),
        ("get_azure_client_secret", "AZURE_CLIENT_SECRET"),
        ("get_databricks_host", "DATABRICKS_HOST"),
        ("get_databricks_token", "DATABRICKS_TOKEN"),
    ],
)
def test_optional_azure_databricks_getters_honor_override(
    monkeypatch, getter_name, env_var
):
    _clear_azure_env(monkeypatch)
    monkeypatch.setenv(env_var, "some-value")
    getter = getattr(config, getter_name)
    assert getter() == "some-value"


def test_get_azure_resource_group_filter_defaults_to_none_when_unset(monkeypatch):
    """R8: unset means whole-subscription scan, not an empty list."""
    _clear_azure_env(monkeypatch)
    assert config.get_azure_resource_group_filter() is None


def test_get_azure_resource_group_filter_parses_comma_separated_list(monkeypatch):
    _clear_azure_env(monkeypatch)
    monkeypatch.setenv("AZURE_RESOURCE_GROUP_FILTER", "airbyte, sonicdashboard-prod,databricks")
    assert config.get_azure_resource_group_filter() == [
        "airbyte",
        "sonicdashboard-prod",
        "databricks",
    ]


def test_get_azure_resource_group_filter_blank_value_is_none(monkeypatch):
    _clear_azure_env(monkeypatch)
    monkeypatch.setenv("AZURE_RESOURCE_GROUP_FILTER", "   ")
    assert config.get_azure_resource_group_filter() is None


# --- BF1 (spec 003 R9/R10/R12; ADR-0031 SS5/SS6, ADR-0032 SS5): LLM ------
# Admin-key getters + day-grain tunables ----------------------------------


def _clear_llm_admin_key_env(monkeypatch):
    monkeypatch.delenv("OPENAI_ADMIN_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_ADMIN_API_KEY", raising=False)
    monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)


def test_missing_llm_admin_credential_error_mirrors_missing_azure_credential_error():
    """BF1 AC1: MissingLLMAdminCredentialError is a distinct RuntimeError
    subclass, not reused from either existing credential-error type."""
    assert issubclass(config.MissingLLMAdminCredentialError, RuntimeError)
    assert config.MissingLLMAdminCredentialError is not config.MissingAzureCredentialError
    assert config.MissingLLMAdminCredentialError is not config.MissingSonicCredentialError


def test_get_openai_admin_api_key_raises_when_unset(monkeypatch):
    _clear_llm_admin_key_env(monkeypatch)
    with pytest.raises(config.MissingLLMAdminCredentialError):
        config.get_openai_admin_api_key()


def test_get_openai_admin_api_key_returns_value_when_set(monkeypatch):
    _clear_llm_admin_key_env(monkeypatch)
    monkeypatch.setenv("OPENAI_ADMIN_API_KEY", "sk-admin-openai-1234")
    assert config.get_openai_admin_api_key() == "sk-admin-openai-1234"


def test_get_openai_admin_api_key_never_returns_placeholder_for_blank_value(monkeypatch):
    """A whitespace-only value must still raise, not return an empty key."""
    _clear_llm_admin_key_env(monkeypatch)
    monkeypatch.setenv("OPENAI_ADMIN_API_KEY", "   ")
    with pytest.raises(config.MissingLLMAdminCredentialError):
        config.get_openai_admin_api_key()


def test_get_anthropic_admin_api_key_raises_when_unset(monkeypatch):
    _clear_llm_admin_key_env(monkeypatch)
    with pytest.raises(config.MissingLLMAdminCredentialError):
        config.get_anthropic_admin_api_key()


def test_get_anthropic_admin_api_key_returns_value_when_set(monkeypatch):
    _clear_llm_admin_key_env(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_ADMIN_API_KEY", "sk-admin-anthropic-5678")
    assert config.get_anthropic_admin_api_key() == "sk-admin-anthropic-5678"


def test_get_anthropic_admin_api_key_never_returns_placeholder_for_blank_value(monkeypatch):
    _clear_llm_admin_key_env(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_ADMIN_API_KEY", "   ")
    with pytest.raises(config.MissingLLMAdminCredentialError):
        config.get_anthropic_admin_api_key()


def test_openai_key_unset_does_not_affect_anthropic_key_getter(monkeypatch):
    """R12: a missing OpenAI credential must not block Anthropic's getter
    (and vice versa) -- each vendor's credential is independent."""
    _clear_llm_admin_key_env(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_ADMIN_API_KEY", "sk-admin-anthropic-5678")
    with pytest.raises(config.MissingLLMAdminCredentialError):
        config.get_openai_admin_api_key()
    assert config.get_anthropic_admin_api_key() == "sk-admin-anthropic-5678"


# --- BF1 AC2: DAILY_RECOMPUTE_BACKFILL_DAYS ------------------------------


def _clear_daily_recompute_backfill_days_env(monkeypatch):
    monkeypatch.delenv("DAILY_RECOMPUTE_BACKFILL_DAYS", raising=False)
    monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)


def test_daily_recompute_backfill_days_defaults_to_two_when_unset(monkeypatch):
    """BF1 AC2 (ADR-0031 SS6, OQ-B4): default width is 2 trailing days."""
    _clear_daily_recompute_backfill_days_env(monkeypatch)
    assert config.get_daily_recompute_backfill_days() == 2
    assert config.DEFAULT_DAILY_RECOMPUTE_BACKFILL_DAYS == 2


def test_daily_recompute_backfill_days_honors_override(monkeypatch):
    _clear_daily_recompute_backfill_days_env(monkeypatch)
    monkeypatch.setenv("DAILY_RECOMPUTE_BACKFILL_DAYS", "5")
    assert config.get_daily_recompute_backfill_days() == 5


def test_daily_recompute_backfill_days_zero_is_a_valid_override(monkeypatch):
    """0 is degenerate (current-day-only sweep) but not invalid, mirroring
    RECOMPUTE_BACKFILL_MONTHS's own 0-is-valid rule."""
    _clear_daily_recompute_backfill_days_env(monkeypatch)
    monkeypatch.setenv("DAILY_RECOMPUTE_BACKFILL_DAYS", "0")
    assert config.get_daily_recompute_backfill_days() == 0


def test_daily_recompute_backfill_days_falls_back_on_invalid_value(monkeypatch):
    _clear_daily_recompute_backfill_days_env(monkeypatch)
    monkeypatch.setenv("DAILY_RECOMPUTE_BACKFILL_DAYS", "not-a-number")
    assert (
        config.get_daily_recompute_backfill_days()
        == config.DEFAULT_DAILY_RECOMPUTE_BACKFILL_DAYS
    )


def test_daily_recompute_backfill_days_falls_back_on_non_int_value(monkeypatch):
    """Rejects a non-int (e.g. a float string) the same way an invalid
    string is rejected -- AC2's 'non-int' clause."""
    _clear_daily_recompute_backfill_days_env(monkeypatch)
    monkeypatch.setenv("DAILY_RECOMPUTE_BACKFILL_DAYS", "2.5")
    assert (
        config.get_daily_recompute_backfill_days()
        == config.DEFAULT_DAILY_RECOMPUTE_BACKFILL_DAYS
    )


def test_daily_recompute_backfill_days_rejects_negative_override(monkeypatch):
    _clear_daily_recompute_backfill_days_env(monkeypatch)
    monkeypatch.setenv("DAILY_RECOMPUTE_BACKFILL_DAYS", "-1")
    assert (
        config.get_daily_recompute_backfill_days()
        == config.DEFAULT_DAILY_RECOMPUTE_BACKFILL_DAYS
    )


def test_recompute_backfill_months_getter_unchanged_by_bf1(monkeypatch):
    """BF1 AC2: get_recompute_backfill_months() (vendor_saas monthly grain)
    is UNCHANGED by the new day-grain getter existing alongside it."""
    _clear_recompute_backfill_months_env(monkeypatch)
    assert config.get_recompute_backfill_months() == 2
    assert config.DEFAULT_RECOMPUTE_BACKFILL_MONTHS == 2


# --- BF1 AC3: DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS -----------------------------


def _clear_day_grain_job_run_max_age_env(monkeypatch):
    monkeypatch.delenv("DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS", raising=False)
    monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)


def test_day_grain_job_run_max_age_hours_defaults_to_one_when_unset(monkeypatch):
    """BF1 AC3 (ADR-0031 SS5, OQ-B4): default is 1.0h for grain='day' runs."""
    _clear_day_grain_job_run_max_age_env(monkeypatch)
    assert config.get_day_grain_job_run_max_age_hours() == 1.0
    assert config.DEFAULT_DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS == 1.0


def test_day_grain_job_run_max_age_hours_honors_override(monkeypatch):
    _clear_day_grain_job_run_max_age_env(monkeypatch)
    monkeypatch.setenv("DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS", "2")
    assert config.get_day_grain_job_run_max_age_hours() == 2.0


def test_day_grain_job_run_max_age_hours_accepts_fractional_override(monkeypatch):
    _clear_day_grain_job_run_max_age_env(monkeypatch)
    monkeypatch.setenv("DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS", "0.5")
    assert config.get_day_grain_job_run_max_age_hours() == 0.5


def test_day_grain_job_run_max_age_hours_falls_back_on_invalid_value(monkeypatch):
    _clear_day_grain_job_run_max_age_env(monkeypatch)
    monkeypatch.setenv("DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS", "not-a-number")
    assert (
        config.get_day_grain_job_run_max_age_hours()
        == config.DEFAULT_DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS
    )


def test_day_grain_job_run_max_age_hours_rejects_non_positive_override(monkeypatch):
    """0/negative would make every `running` grain='day' row 'immediately
    stale' -- a misconfiguration the reaper must refuse, mirroring
    get_job_run_max_age_hours's own non-positive rejection."""
    _clear_day_grain_job_run_max_age_env(monkeypatch)
    monkeypatch.setenv("DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS", "0")
    assert (
        config.get_day_grain_job_run_max_age_hours()
        == config.DEFAULT_DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS
    )
    monkeypatch.setenv("DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS", "-3")
    assert (
        config.get_day_grain_job_run_max_age_hours()
        == config.DEFAULT_DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS
    )


def test_day_grain_bound_is_tighter_than_month_grain_bound():
    """BF1 AC3 (ADR-0031 SS5): the day-grain reaper bound must stay strictly
    tighter than the unchanged month-grain bound -- a hung day-run should
    never linger as long as a hung monthly run before being reaped."""
    assert (
        config.DEFAULT_DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS
        < config.DEFAULT_JOB_RUN_MAX_AGE_HOURS
    )


def test_job_run_max_age_hours_getter_unchanged_by_bf1(monkeypatch):
    """BF1 AC3: get_job_run_max_age_hours() (vendor_saas monthly grain) is
    UNCHANGED by the new day-grain getter existing alongside it."""
    _clear_job_run_max_age_env(monkeypatch)
    assert config.get_job_run_max_age_hours() == config.DEFAULT_JOB_RUN_MAX_AGE_HOURS
    assert config.DEFAULT_JOB_RUN_MAX_AGE_HOURS == 5.0
