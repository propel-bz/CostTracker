"""C8 AC4 -- rate-limit seam for a FUTURE W3 to attach a coarse limit to
`POST /api/refresh`.

W3 (the actual HTTP endpoint) does not exist yet (still "NOT built" per
plan.md's Reality Check table as of this session) -- this module is
deliberately *only* the extension point: a small `RateLimiter` protocol
every limiter (real or no-op) implements, a `NoRateLimiter` default that
never limits, and one concrete reference implementation
(`FixedWindowRateLimiter`) W3 can wire in later or replace outright without
touching `worker.scheduler.RecomputeScheduler.dispatch_refresh`'s call site
at all -- it only ever calls `limiter.allow(key)`.

Why this exists now, before W3: RK-DOS's threat model is specifically that
`POST /api/refresh` will eventually be reachable by ANYONE on the trusted
network with no role restriction (R13 amendment, ADR-0005 control 3) --
"coarse limit" is explicitly named in tasks.md C8 AC4 / plan.md RK-DOS as a
second, independent control layered on top of C8 AC3's single-flight
advisory lock (the lock stops two runs writing concurrently; the rate limit
stops a caller from *spamming dispatch attempts*, most of which would
resolve to `skipped_concurrent` today but would still burn a DB round-trip
and an executor slot each time with no limiter attached at all).
"""
from __future__ import annotations

import threading
import time
from typing import Dict, List, Protocol, runtime_checkable


@runtime_checkable
class RateLimiter(Protocol):
    """The whole seam: one method, one boolean. Any object exposing this
    shape is a valid limiter -- `dispatch_refresh` never inspects anything
    else about it."""

    def allow(self, key: str) -> bool:
        """Return True if a call keyed by `key` may proceed right now, False
        if it must be refused. The exact refusal response shape (HTTP 429,
        an EnqueueOutcome-style `"rate_limited"` status, ...) is W3's job,
        not this seam's -- `dispatch_refresh` only surfaces the boolean as
        `DispatchOutcome(status="rate_limited")`.
        """
        ...


class NoRateLimiter:
    """The default: never limits. Nothing in this codebase yet has an
    unauthenticated HTTP caller of the dispatch seam (W3 unbuilt), so every
    existing caller (CLI, tests, a future co-located scheduler's own
    `trigger_now`) is unaffected until W3 explicitly wires a real limiter
    in via `RecomputeScheduler(dispatch_rate_limiter=...)` or a per-call
    `dispatch_refresh(rate_limiter=...)` override.
    """

    def allow(self, key: str) -> bool:  # noqa: ARG002 - key intentionally unused
        return True


class FixedWindowRateLimiter:
    """A minimal, dependency-free, thread-safe fixed-window limiter: at most
    `max_calls` calls per `window_seconds`, per `key`. A reference
    implementation for W3 to wire onto `POST /api/refresh` -- coarse by
    design (RK-DOS only needs "not unbounded", not a general-purpose
    rate-limiting library), and intentionally in-process/in-memory (matching
    ADR-0018's single-process/singleton-scheduler topology -- there is only
    ever one process to hold this state in v1).
    """

    def __init__(
        self,
        *,
        max_calls: int,
        window_seconds: float,
        clock=time.monotonic,
    ) -> None:
        if max_calls < 1:
            raise ValueError("max_calls must be >= 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")
        self._max_calls = max_calls
        self._window_seconds = window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._calls: Dict[str, List[float]] = {}

    def allow(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            recent = [t for t in self._calls.get(key, []) if now - t < self._window_seconds]
            if len(recent) >= self._max_calls:
                self._calls[key] = recent
                return False
            recent.append(now)
            self._calls[key] = recent
            return True
