"""Tests for C8 AC6: the singleton-scheduler (ADR-0018 SS3) startup guard.

Deliberately imports ONLY app.web.config -- not app.web.main or
app.web.costs_api (W2's files, out of this ticket's scope and, per this
ticket's own instructions, concurrently being edited by another agent).
`check_singleton_scheduler_precondition` lives in app.web.config precisely
so it (and its tests) do not need to touch either of those files.
"""
from __future__ import annotations

import logging

import pytest

from app.web.config import check_singleton_scheduler_precondition

_WORKER_COUNT_ENV_VARS = ("WEB_WORKERS", "UVICORN_WORKERS", "WEB_CONCURRENCY")


@pytest.fixture(autouse=True)
def _clear_worker_count_env_vars(monkeypatch):
    for var in _WORKER_COUNT_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


def _warned(caplog) -> bool:
    return any("multi_worker_misconfiguration" in r.message for r in caplog.records)


@pytest.mark.parametrize("var", _WORKER_COUNT_ENV_VARS)
def test_warns_when_a_worker_count_env_var_exceeds_one(monkeypatch, caplog, var):
    monkeypatch.setenv(var, "4")
    with caplog.at_level(logging.WARNING):
        check_singleton_scheduler_precondition()
    assert _warned(caplog), f"expected a multi-worker warning for {var}=4"


@pytest.mark.parametrize("var", _WORKER_COUNT_ENV_VARS)
def test_no_warning_when_unset(monkeypatch, caplog, var):
    with caplog.at_level(logging.WARNING):
        check_singleton_scheduler_precondition()
    assert not _warned(caplog)


@pytest.mark.parametrize("var", _WORKER_COUNT_ENV_VARS)
def test_no_warning_when_exactly_one(monkeypatch, caplog, var):
    monkeypatch.setenv(var, "1")
    with caplog.at_level(logging.WARNING):
        check_singleton_scheduler_precondition()
    assert not _warned(caplog)


def test_invalid_worker_count_value_does_not_warn_or_raise(monkeypatch, caplog):
    monkeypatch.setenv("WEB_WORKERS", "not-a-number")
    with caplog.at_level(logging.WARNING):
        check_singleton_scheduler_precondition()  # must not raise
    assert not _warned(caplog)


def test_never_raises_even_when_misconfigured(monkeypatch):
    monkeypatch.setenv("WEB_WORKERS", "8")
    check_singleton_scheduler_precondition()  # no exception expected
