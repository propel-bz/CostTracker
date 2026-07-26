"""Tests for worker.rate_limit (C8 AC4): the pluggable rate-limiter seam a
FUTURE W3 will attach to POST /api/refresh.

No database, no HTTP layer -- this module and W3's own eventual wiring are
deliberately decoupled (W3 does not exist yet); these tests only prove the
seam itself (the Protocol shape + the two concrete implementations) works.
"""
from __future__ import annotations

import unittest

from worker.rate_limit import FixedWindowRateLimiter, NoRateLimiter, RateLimiter


class NoRateLimiterTests(unittest.TestCase):
    def test_always_allows(self):
        limiter = NoRateLimiter()
        for _ in range(50):
            self.assertTrue(limiter.allow("refresh"))

    def test_satisfies_the_rate_limiter_protocol(self):
        self.assertIsInstance(NoRateLimiter(), RateLimiter)


class FixedWindowRateLimiterTests(unittest.TestCase):
    def test_allows_up_to_max_calls_then_refuses(self):
        limiter = FixedWindowRateLimiter(max_calls=2, window_seconds=60)
        self.assertTrue(limiter.allow("refresh"))
        self.assertTrue(limiter.allow("refresh"))
        self.assertFalse(limiter.allow("refresh"))
        self.assertFalse(limiter.allow("refresh"))

    def test_window_expiry_allows_again(self):
        clock = {"t": 0.0}
        limiter = FixedWindowRateLimiter(
            max_calls=1, window_seconds=10, clock=lambda: clock["t"]
        )
        self.assertTrue(limiter.allow("refresh"))
        self.assertFalse(limiter.allow("refresh"))
        clock["t"] = 10.5  # past the window
        self.assertTrue(limiter.allow("refresh"))

    def test_keys_are_independent(self):
        limiter = FixedWindowRateLimiter(max_calls=1, window_seconds=60)
        self.assertTrue(limiter.allow("a"))
        self.assertFalse(limiter.allow("a"))
        self.assertTrue(limiter.allow("b"))

    def test_rejects_invalid_construction(self):
        with self.assertRaises(ValueError):
            FixedWindowRateLimiter(max_calls=0, window_seconds=60)
        with self.assertRaises(ValueError):
            FixedWindowRateLimiter(max_calls=1, window_seconds=0)
        with self.assertRaises(ValueError):
            FixedWindowRateLimiter(max_calls=1, window_seconds=-5)

    def test_satisfies_the_rate_limiter_protocol(self):
        self.assertIsInstance(
            FixedWindowRateLimiter(max_calls=1, window_seconds=1), RateLimiter
        )

    def test_thread_safe_under_concurrent_calls(self):
        import threading

        limiter = FixedWindowRateLimiter(max_calls=10, window_seconds=60)
        allowed = []
        lock = threading.Lock()

        def _hit():
            result = limiter.allow("k")
            with lock:
                allowed.append(result)

        threads = [threading.Thread(target=_hit) for _ in range(30)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5)

        self.assertEqual(len(allowed), 30)
        self.assertEqual(sum(1 for a in allowed if a), 10, "exactly max_calls should be allowed")


if __name__ == "__main__":
    unittest.main()
