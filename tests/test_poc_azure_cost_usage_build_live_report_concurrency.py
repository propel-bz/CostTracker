"""Tests for `poc_azure_cost_usage.py::build_live_report`'s CONCURRENCY (2026-07-21 perf fix).

DEVIATION NOTE (stated explicitly, not buried): `poc_azure_cost_usage.py` is normally called
AS-IS and never modified by the Azure Live Cost Source feature -- see
`app/compute/azure_infra_cost.py`'s own module docstring and plan.md's Explicit Non-Approach:
"Rejected: reimplementing/modifying poc_azure_cost_usage.py's pricing, discovery, or honesty
logic." This test file (and the change it tests) is a deliberate, narrow exception to that rule:
`build_live_report`'s own EXECUTION STRATEGY (strictly sequential, one resource at a time -> a
bounded pool of `threading.Thread(daemon=True)` workers shared across every resource type) was the
actual root cause of AZURE_BUILD_TIMEOUT_SECONDS (app/compute/azure_infra_cost.py) firing in real
production runs against the ~238-resource real subscription -- NOT a hang, NOT an auth failure,
just too slow run one-at-a-time. Nothing about WHAT is computed changed: same fetch_*/calc_*
functions, same pricing/discovery/honesty logic, same resource discovery.

SECOND PASS (same day, QA-caught regression, not theoretical): the FIRST version of this fix used
`concurrent.futures.ThreadPoolExecutor`. QA independently reproduced a real process-hang
regression: `ThreadPoolExecutor` worker threads are non-daemon, and `concurrent.futures.thread`
registers a PROCESS-WIDE `atexit` hook that joins every thread any executor anywhere in the
process has ever spawned, with no timeout -- reintroducing, one call-frame deeper, exactly the
hazard `app/compute/azure_infra_cost.py`'s own `AZURE_BUILD_TIMEOUT_SECONDS` guard was built to
avoid (that module hit and fixed this SAME class of bug once already; see its own DEVIATION note
above `AzureInfraCostSource.build()`). Fixed by replacing `ThreadPoolExecutor` with a plain bounded
pool of daemon `threading.Thread`s in `poc_azure_cost_usage._run_resource_tasks` -- see that
function's own DEVIATION HISTORY docstring for the full account. `TestStuckTaskDoesNotHangProcess`
below is the regression test for that specific failure mode.

No test file previously existed for `poc_azure_cost_usage.py` itself (grepped for one before
writing this -- only `tests/test_azure_infra_cost.py` existed, and it never exercises
`build_live_report`'s own internals; every test there monkeypatches `build_live_report` wholesale
at the `app.compute.azure_infra_cost` module boundary). These are the first direct tests of
`build_live_report`'s own internals, added specifically to prove four things about the
parallelization:
  1. It produces the identical CONTENT and ORDER of `lines` the (former) strictly-sequential
     per-type-then-per-resource loop would have -- confirmed order-independent for every real
     consumer (`app.compute.azure_infra_cost.classify_and_aggregate` sums/classifies the whole
     list regardless of order, and no existing test depends on `report.lines` order), but
     preserved anyway since the parallel implementation costs nothing extra to do so.
  2. It actually runs concurrently, bounded by `AZURE_FETCH_MAX_WORKERS` (not unbounded, and not
     accidentally still fully serial despite the refactor).
  3. It preserves this script's EXISTING (pre-fix) per-resource failure behavior exactly: today,
     an uncaught exception from any single resource's fetch/calc already propagates and fails the
     WHOLE (sequential) build -- there is no per-resource try/except around a fetch_*/calc_* pair
     anywhere in `build_live_report` (only around the two nested ARM discovery calls inside the
     AKS block, which this parallelization does not touch). This fix does NOT add new per-
     resource isolation or 429/throttling handling -- that is a genuine PRE-EXISTING gap in this
     script (confirmed: zero matches for "429"/"retry"/"backoff"/"Retry-After" anywhere in
     poc_azure_cost_usage.py), not something newly introduced or newly solved here.
  4. A genuinely-stuck synthetic task does NOT prevent the whole PROCESS from exiting promptly --
     proven with a real subprocess (see TestStuckTaskDoesNotHangProcess), since this is a claim
     about interpreter-shutdown/atexit behavior that an in-process assertion cannot observe.

All network-facing pieces actually exercised below (`list_resources_by_type`, and whichever
`fetch_*`/`calc_*` pair each test needs) are monkeypatched -- zero real network calls anywhere in
this file. `AzureAuth`/`ARMClient`/`LogAnalyticsQueryClient`/`RetailPriceCache` are still
constructed for real by `build_live_report` (their constructors alone do no I/O -- confirmed by
reading them), and `DATABRICKS_HOST`/`DATABRICKS_TOKEN` are forced unset in every test so the one
always-included Databricks task also makes zero network calls (mirrors this script's own
`env={}` trick in `build_mock_report`).
"""
from __future__ import annotations

import subprocess
import sys
import threading
import time

import pytest

import poc_azure_cost_usage as poc


def _res(marker: str) -> dict:
    return {"id": marker, "name": marker, "kind": ""}


def _no_databricks_network_call(monkeypatch):
    monkeypatch.delenv("DATABRICKS_HOST", raising=False)
    monkeypatch.delenv("DATABRICKS_TOKEN", raising=False)


def _empty_inventory(*_a, **_kw):
    return []


# --------------------------------------------------------------------------
# 1. Content/order equivalence with the (former) sequential version.
# --------------------------------------------------------------------------

class TestLinesContentAndOrderMatchSequentialExpectation:
    def test_multi_type_run_matches_sequential_order_exactly(self, monkeypatch):
        _no_databricks_network_call(monkeypatch)

        inventory = {
            poc.RT_REDIS: [_res("redis-1"), _res("redis-2")],
            poc.RT_STORAGE_ACCOUNT: [_res("storage-1")],
            poc.RT_VM: [_res("vm-1"), _res("vm-2")],
        }

        def fake_list_resources_by_type(arm, subscription_id, resource_type, resource_groups):
            return inventory.get(resource_type, [])

        def fake_fetch_redis_classic(arm, resource_id):
            return resource_id

        def fake_calc_redis_line(raw, retail, period_start, period_end):
            return poc.UsageCostLine(
                resource_name=raw, resource_group="rg", resource_type=poc.RT_REDIS,
                category="Redis (time-based)", method="computed", amount_usd=1.0,
            )

        def fake_fetch_storage_account(arm, resource_id, period_start, period_end):
            return resource_id

        def fake_calc_storage_account_lines(raw, retail, period_start, period_end):
            return [poc.UsageCostLine(
                resource_name=raw, resource_group="rg", resource_type=poc.RT_STORAGE_ACCOUNT,
                category="Storage account -- Blob capacity", method="computed", amount_usd=2.0,
            )]

        def fake_fetch_standalone_vm(arm, subscription_id, resource_id, period_start, period_end):
            return resource_id

        def fake_calc_vm_line(raw, retail, period_start, period_end):
            return poc.UsageCostLine(
                resource_name=raw, resource_group="rg", resource_type=poc.RT_VM,
                category="Virtual Machine", method="computed", amount_usd=3.0,
            )

        monkeypatch.setattr(poc, "list_resources_by_type", fake_list_resources_by_type)
        monkeypatch.setattr(poc, "fetch_redis_classic", fake_fetch_redis_classic)
        monkeypatch.setattr(poc, "calc_redis_line", fake_calc_redis_line)
        monkeypatch.setattr(poc, "fetch_storage_account", fake_fetch_storage_account)
        monkeypatch.setattr(poc, "calc_storage_account_lines", fake_calc_storage_account_lines)
        monkeypatch.setattr(poc, "fetch_standalone_vm", fake_fetch_standalone_vm)
        monkeypatch.setattr(poc, "calc_vm_line", fake_calc_vm_line)

        report = poc.build_live_report("sub-1", "2026-07", None)

        names = [l.resource_name for l in report.lines]
        # Sequential-equivalent expected order: Redis (both) -> Storage -> VM (both) -> Databricks
        # (Postgres/Cognitive/ServerFarm/Site/StaticSite/LogAnalytics/AKS/ContainerApp all empty).
        assert names == ["redis-1", "redis-2", "storage-1", "vm-1", "vm-2", "(Databricks workspace)"]
        assert report.lines[-1].method == "unavailable"  # Databricks, env vars unset
        assert not report.mock

    def test_empty_subscription_yields_only_the_databricks_line(self, monkeypatch):
        _no_databricks_network_call(monkeypatch)
        monkeypatch.setattr(poc, "list_resources_by_type", _empty_inventory)

        report = poc.build_live_report("sub-1", "2026-07", None)

        assert len(report.lines) == 1
        assert report.lines[0].resource_name == "(Databricks workspace)"
        assert report.lines[0].method == "unavailable"


# --------------------------------------------------------------------------
# 2. Bounded concurrency: real parallel execution, capped at AZURE_FETCH_MAX_WORKERS.
# --------------------------------------------------------------------------

class TestBoundedConcurrency:
    def test_concurrent_execution_is_bounded_by_max_workers(self, monkeypatch):
        """9 synthetic Redis resources, each holding a slot for 60ms; the worker pool is
        shrunk to 3 for this test (independent of production's real AZURE_FETCH_MAX_WORKERS,
        which stays 16) so the bound is provably exercised without needing 17+ resources."""
        _no_databricks_network_call(monkeypatch)
        monkeypatch.setattr(poc, "AZURE_FETCH_MAX_WORKERS", 3)

        n = 9
        resources = [_res(f"redis-{i}") for i in range(n)]
        monkeypatch.setattr(
            poc, "list_resources_by_type",
            lambda arm, sub, rtype, rgs: resources if rtype == poc.RT_REDIS else [],
        )

        lock = threading.Lock()
        in_flight = 0
        max_seen = 0

        def fake_fetch_redis_classic(arm, resource_id):
            nonlocal in_flight, max_seen
            with lock:
                in_flight += 1
                max_seen = max(max_seen, in_flight)
            time.sleep(0.06)
            with lock:
                in_flight -= 1
            return resource_id

        def fake_calc_redis_line(raw, retail, period_start, period_end):
            return poc.UsageCostLine(
                resource_name=raw, resource_group="rg", resource_type=poc.RT_REDIS,
                category="Redis (time-based)", method="computed", amount_usd=1.0,
            )

        monkeypatch.setattr(poc, "fetch_redis_classic", fake_fetch_redis_classic)
        monkeypatch.setattr(poc, "calc_redis_line", fake_calc_redis_line)

        started = time.monotonic()
        report = poc.build_live_report("sub-1", "2026-07", None)
        elapsed = time.monotonic() - started

        assert len(report.lines) == n + 1  # + Databricks
        # Bounded: never more than the pool size concurrently in flight.
        assert max_seen <= 3, f"expected at most 3 concurrent fetches, observed {max_seen}"
        # Real parallelism: more than one resource actually overlapped (not silently serial).
        assert max_seen >= 2, f"expected genuine overlap (>=2 concurrent), observed {max_seen}"
        # Real speedup: 9 resources x 60ms serially would take >=540ms; bounded-3 concurrency
        # should finish well under that. Generous margin for slow/loaded CI.
        assert elapsed < 0.4, f"expected concurrent speedup, took {elapsed:.3f}s"

    def test_default_max_workers_constant_is_a_sane_bound(self):
        """AZURE_FETCH_MAX_WORKERS must be a small, explicit, named bound -- not unbounded
        parallelism (ARM/Monitor/Retail throttle) and not effectively serial (defeats the fix)."""
        assert 1 < poc.AZURE_FETCH_MAX_WORKERS <= 64


# --------------------------------------------------------------------------
# 3. Per-resource failure isolation is UNCHANGED from the sequential version: a single
#    resource's exception still fails the whole build. This is a preserved PRE-EXISTING
#    behavior (fail-loud, no per-resource try/except), not new isolation added by this fix.
# --------------------------------------------------------------------------

class TestPerResourceFailureIsolationUnchanged:
    def test_a_single_resource_exception_propagates_and_fails_the_whole_build(self, monkeypatch):
        _no_databricks_network_call(monkeypatch)

        resources = [_res("redis-1"), _res("redis-2"), _res("redis-3")]
        monkeypatch.setattr(
            poc, "list_resources_by_type",
            lambda arm, sub, rtype, rgs: resources if rtype == poc.RT_REDIS else [],
        )

        class _SyntheticFetchFailure(RuntimeError):
            pass

        def fake_fetch_redis_classic(arm, resource_id):
            if resource_id == "redis-2":
                raise _SyntheticFetchFailure("synthetic network failure for redis-2")
            return resource_id

        def fake_calc_redis_line(raw, retail, period_start, period_end):
            return poc.UsageCostLine(
                resource_name=raw, resource_group="rg", resource_type=poc.RT_REDIS,
                category="Redis (time-based)", method="computed", amount_usd=1.0,
            )

        monkeypatch.setattr(poc, "fetch_redis_classic", fake_fetch_redis_classic)
        monkeypatch.setattr(poc, "calc_redis_line", fake_calc_redis_line)

        # Exactly the sequential-era behavior: the exception propagates out of
        # build_live_report itself (NOT swallowed into an "unavailable" UsageCostLine --
        # there is no such per-resource isolation in this script, before or after this fix).
        with pytest.raises(_SyntheticFetchFailure, match="redis-2"):
            poc.build_live_report("sub-1", "2026-07", None)

    def test_aks_nested_discovery_failure_isolation_is_preserved_verbatim(self, monkeypatch):
        """The ONE piece of pre-existing per-call isolation in build_live_report: a failure
        listing VM Scale Sets in an AKS cluster's node resource group yields an "unavailable"
        UsageCostLine for that cluster instead of raising -- unchanged by this fix, and now
        exercised concurrently with every other resource type via the shared pool."""
        _no_databricks_network_call(monkeypatch)

        aks_cluster = _res("aks-1")
        monkeypatch.setattr(
            poc, "list_resources_by_type",
            lambda arm, sub, rtype, rgs: [aks_cluster] if rtype == poc.RT_AKS else [],
        )

        def fake_fetch_aks_cluster(arm, resource_id):
            return poc.RawAksCluster(
                resource_id=resource_id, name="aks-1", resource_group="rg", location="eastus",
                sku_tier="Free", node_resource_group="MC_rg_aks-1_eastus", created_at=None,
            )

        def fake_calc_aks_control_plane_line(raw, retail, period_start, period_end):
            return poc.UsageCostLine(
                resource_name=raw.name, resource_group=raw.resource_group, resource_type=poc.RT_AKS,
                category="AKS control plane", method="computed", amount_usd=0.0,
            )

        def fake_list_paginated(self, path, api_version, params=None):
            raise RuntimeError("synthetic ARM listing failure")

        monkeypatch.setattr(poc, "fetch_aks_cluster", fake_fetch_aks_cluster)
        monkeypatch.setattr(poc, "calc_aks_control_plane_line", fake_calc_aks_control_plane_line)
        monkeypatch.setattr(poc.ARMClient, "list_paginated", fake_list_paginated)

        report = poc.build_live_report("sub-1", "2026-07", None)

        aks_lines = [l for l in report.lines if l.resource_type in (poc.RT_AKS, poc.RT_VMSS)]
        assert len(aks_lines) == 2  # control-plane line + the discovery-failure "unavailable" line
        assert aks_lines[0].method == "computed"
        assert aks_lines[1].method == "unavailable"
        assert "Could not list VM Scale Sets" in aks_lines[1].note


# --------------------------------------------------------------------------
# 4. Regression test for the QA-caught process-hang bug: a genuinely-stuck synthetic task must
#    NOT prevent the whole PROCESS from exiting promptly once AzureInfraCostSource.build() has
#    already returned/raised. This is fundamentally a claim about interpreter-shutdown/atexit
#    behavior -- an in-process pytest assertion cannot observe it (the hang only manifests when
#    the PROCESS itself tries to exit, which never happens mid-test-run) -- so this spawns a real
#    child `python` subprocess, exactly like QA's own reproduction, and asserts on its wall-clock
#    exit time and exit code from the OUTSIDE.
# --------------------------------------------------------------------------

_CHILD_SCRIPT = """
import time
import app.compute.azure_infra_cost as aic
import poc_azure_cost_usage as poc

aic.AZURE_BUILD_TIMEOUT_SECONDS = 0.5
poc.list_resources_by_type = lambda arm, sub, rtype, rgs: (
    [{"id": "redis-stuck", "name": "redis-stuck", "kind": ""}] if rtype == poc.RT_REDIS else [])
# A task that never returns in any realistic test run -- if ANY leftover non-daemon thread
# (e.g. from a reintroduced concurrent.futures.ThreadPoolExecutor) is still tracked by the
# interpreter's atexit machinery, this is what would make the whole process refuse to exit.
poc.fetch_redis_classic = lambda arm, rid: time.sleep(9999)

src = aic.AzureInfraCostSource(subscription_id="fake-sub-for-regression-test")
t0 = time.monotonic()
try:
    src.build("2026-07")
except aic.AzureReportError:
    pass
print(f"BUILD_RETURNED_AT={time.monotonic() - t0:.3f}")
# Falling off the end of the script here is the actual test: does the interpreter exit
# promptly, or does it hang waiting to join an abandoned worker thread?
"""


class TestStuckTaskDoesNotHangProcess:
    def test_genuinely_stuck_fetch_does_not_block_process_exit(self):
        """THE regression proof for the ThreadPoolExecutor-atexit bug QA caught and reproduced:
        with AZURE_BUILD_TIMEOUT_SECONDS patched down to 0.5s and one resource's fetch stuck in
        an effectively-permanent sleep(9999), the child process must exit ON ITS OWN, with exit
        code 0, close to the 0.5s guard boundary -- NOT hang until an external timeout kills it,
        and NOT wait anywhere close to the 9999s stuck sleep."""
        import pathlib

        repo_root = pathlib.Path(__file__).resolve().parent.parent

        started = time.monotonic()
        try:
            proc = subprocess.run(
                [sys.executable, "-c", _CHILD_SCRIPT],
                cwd=str(repo_root),
                capture_output=True,
                text=True,
                timeout=15,  # generous outer bound; a hang would previously have needed to be
                             # killed by exactly this kind of external timeout -- if THIS fires,
                             # the regression is back
            )
        except subprocess.TimeoutExpired as exc:
            pytest.fail(
                f"child process did not exit within 15s on its own -- the process-hang "
                f"regression is back. stdout so far: {exc.stdout!r}"
            )
        elapsed = time.monotonic() - started

        assert proc.returncode == 0, (
            f"child process exited with {proc.returncode}, stderr:\n{proc.stderr}"
        )
        assert "BUILD_RETURNED_AT=" in proc.stdout, f"unexpected stdout: {proc.stdout!r}"
        # The whole process (import + build() call + exit) must complete close to the 0.5s
        # guard boundary, nowhere near the 9999s stuck sleep -- generous margin for a real
        # subprocess's own interpreter startup/import overhead.
        assert elapsed < 10.0, (
            f"child process took {elapsed:.2f}s to exit -- expected well under 10s (~0.5s "
            f"guard + startup overhead), not anywhere close to the 9999s stuck sleep"
        )
