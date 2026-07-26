"""W3 second hotfix regression test (2026-07-20): permanent coverage for the
EMPTY-Langfuse-credential fallback path in
`app/web/refresh.py::_production_produce_records_factory()`.

Context (see that function's own "LANGFUSE WIRING (2026-07-20)" comment):
before this fix, the factory hardcoded `langfuse=None` unconditionally. The
fix constructs a real `LangfuseSource(host, public_key, secret_key)` and
wraps ONLY that call in `except MissingCredentialError: langfuse = None` --
so an empty/missing credential still degrades to `langfuse=None` (the `llm`
category Blocks with a real "not fully set" reason, same observable
behaviour as before), but now via a real construction attempt + a real
caught exception, not a hardcoded value. QA independently verified this live
(an empty `LANGFUSE_SECRET_KEY` blocks gracefully) but flagged that no
permanent regression test exercises the ACTUAL `except MissingCredentialError`
catch this fix added -- as opposed to just `LangfuseSource.__init__` in
isolation (already covered by
test_sonic_source_adapters.py::TestLangfuseSourceV1::
test_construction_requires_all_three_credentials, which does not touch
`_production_produce_records_factory` at all).

Distinct from the OTHER credential-fallback variant (a non-empty-but-WRONG
credential, e.g. a rotated/fake secret key): that one is NOT caught here --
`LangfuseSource.__init__` only checks presence, not validity, so a
present-but-wrong credential constructs successfully and fails later at the
first real HTTP call, one layer up inside `compute_llm_cost_facts`'s
SEPARATE, pre-existing broad `except Exception` (app/compute/llm_cost.py
~line 285). See tests/test_llm_cost.py::TestAC3BlockedNotZero::
test_non_empty_but_invalid_langfuse_credential_blocks_via_broad_except_not_crash
for that mechanism's own dedicated regression test.

This test isolates JUST the credential-fallback branch: SonicDB, FathomSource,
NotionSource, the app-owned `get_connection()`, and `default_produce_records_
factory` are all mocked out (none of this ticket's regression lives in those
constructions, and exercising them for real would require live Sonic/Fathom/
Notion credentials this test has no business depending on) -- `LangfuseSource`
and `MissingCredentialError` are left REAL and unmocked, so the actual
construction-time raise/catch this fix added is genuinely exercised, not
assumed. No real network call is made anywhere in this test (LangfuseSource's
`__init__` never makes one; only `cost_by_session`/`_query_window` do, and
neither is invoked here since the returned `_produce` closure is never
called).
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import worker.config as worker_config
from app.web.refresh import _production_produce_records_factory


def test_empty_langfuse_credential_is_caught_and_falls_back_to_langfuse_none(monkeypatch):
    # Isolate from the real .env this repo's suite otherwise runs with (real
    # Langfuse credentials are present there as of this session) -- avoid
    # `load_dotenv()` re-populating anything this test didn't explicitly set,
    # matching tests/test_worker_config.py's own established convention for
    # neutralizing load_dotenv() in an env-var-sensitive test.
    monkeypatch.setattr(worker_config, "load_dotenv", lambda path=".env": None)

    monkeypatch.setenv("LANGFUSE_HOST", "https://prompt.propel.build")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-fake-for-this-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "")  # the EMPTY-credential case this test targets
    monkeypatch.setenv("FATHOM_API_KEY", "fathom-fake-for-this-test")
    monkeypatch.setenv("NOTION_API_KEY", "notion-fake-for-this-test")

    fake_sonic_db = MagicMock(name="fake_sonic_db")
    fake_app_conn = MagicMock(name="fake_app_conn")
    captured_kwargs = {}

    def _fake_default_produce_records_factory(**kwargs):
        captured_kwargs.update(kwargs)
        return lambda period, run_id: []

    with patch("sonic_source_adapters.SonicDB", return_value=fake_sonic_db) as mock_sonic_db_cls, \
         patch("sonic_source_adapters.FathomSource", return_value=MagicMock(name="fake_fathom")), \
         patch("sonic_source_adapters.NotionSource", return_value=MagicMock(name="fake_notion")), \
         patch("worker.scheduler.get_connection", return_value=fake_app_conn) as mock_get_conn, \
         patch(
             "worker.scheduler.default_produce_records_factory",
             side_effect=_fake_default_produce_records_factory,
         ) as mock_default_factory:
        # The core proof of "does not crash": if the fix's `except
        # MissingCredentialError` were missing/broken, THIS call would raise
        # MissingCredentialError and this test would fail/error here, never
        # reaching the asserts below.
        produce = _production_produce_records_factory()

    assert callable(produce)
    mock_sonic_db_cls.assert_called_once()
    mock_get_conn.assert_called_once()
    mock_default_factory.assert_called_once()

    # AC2's core assertion: the empty LANGFUSE_SECRET_KEY was caught by this
    # fix's `except MissingCredentialError` (raised by LangfuseSource's own
    # __init__, no network call) -- `langfuse_vendor_share=None` reaches
    # default_produce_records_factory, exactly the graceful-block contract
    # `compute_llm_cost_facts` expects (`langfuse_vendor_share is None` ->
    # real "not fully set" blocked_reason for BOTH vendor slices, R13), never
    # a raised exception propagating out of this factory.
    #
    # BC6 UPDATE (specs/003-daily-granularity-and-llm-vendor-split/tasks.md):
    # `run_orchestrator`'s `langfuse=` kwarg was renamed/replaced by
    # `langfuse_vendor_share=` (BC4 rewrote `compute_llm_cost_facts`'s entire
    # signature; `app/web/refresh.py` was updated in the same ticket to wrap
    # the real `LangfuseSource` in `LangfuseVendorShareSource` and to
    # construct BC1/BC2's `anthropic_provider`/`openai_provider` too) -- this
    # test's assertion is updated to match the new kwarg name, same
    # observable contract (None on a missing/empty credential).
    assert "langfuse_vendor_share" in captured_kwargs
    assert captured_kwargs["langfuse_vendor_share"] is None
    assert "anthropic_provider" in captured_kwargs
    assert "openai_provider" in captured_kwargs

    # The OTHER half of this same fix -- session_org_resolver, previously
    # omitted entirely (would have silently dumped every session into
    # "unattributed") -- is also correctly wired, not just the langfuse=None
    # fallback in isolation.
    assert captured_kwargs["session_org_resolver"] == fake_sonic_db.get_session_org_map

    # Sanity: the OTHER constructions this factory performs are unaffected
    # by the Langfuse-specific fallback (they still receive the real mocked
    # objects, not silently skipped or replaced).
    assert captured_kwargs["conn"] is fake_app_conn
    assert captured_kwargs["sonic_db"] is fake_sonic_db
