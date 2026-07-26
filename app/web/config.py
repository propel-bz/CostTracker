"""Bind-address / port resolution for the web skeleton.

ADR-0005 control 1 is the single control the whole "ship unauthenticated on
the trusted network" posture rests on: "Bind to an internal-only interface /
require VPN. The service must never listen on a public interface." That
control is a deployment precondition (enforced at deploy, re-checked when
network topology changes) -- but this module makes it **config-enforced** as
well (W1 AC3), by refusing to resolve an all-interfaces/public bind host
unless an operator explicitly opts in, rather than silently doing whatever
`WEB_HOST` says.

Loads `.env` via `worker.config.load_dotenv` (same precedence rule: real
process env vars always win) so local dev matches the rest of the app
without a second dotenv implementation.
"""
from __future__ import annotations

import logging
import os

from worker.config import load_dotenv

# Safe default: loopback-only. An operator who needs the service reachable
# from elsewhere on the trusted internal network sets WEB_HOST to that
# specific internal/VPN interface address explicitly -- never a silent
# framework default of "all interfaces".
DEFAULT_WEB_HOST = "127.0.0.1"
DEFAULT_WEB_PORT = 8000

# Hosts that mean "listen on every interface", i.e. potentially public.
# Refusing these by default is what makes control 1 config-enforced rather
# than purely a deployment-doc precondition.
_PUBLIC_BIND_HOSTS = {"0.0.0.0", "::", "*"}

_TRUTHY = {"1", "true", "yes", "on"}


class PublicBindRefusedError(RuntimeError):
    """Raised when WEB_HOST resolves to an all-interfaces bind without the
    explicit WEB_ALLOW_PUBLIC_BIND opt-out.

    ADR-0005's whole unauthenticated-v1 posture assumes the service is
    unreachable off the trusted network; binding all interfaces is exactly
    the misconfiguration control 1 exists to prevent, so this fails closed
    instead of silently starting a public listener.
    """


def resolve_bind_host() -> str:
    """Return the interface to bind, refusing an unacknowledged public bind.

    WEB_HOST unset -> DEFAULT_WEB_HOST (loopback). WEB_HOST set to an
    all-interfaces value ("0.0.0.0" / "::" / "*") raises
    PublicBindRefusedError UNLESS WEB_ALLOW_PUBLIC_BIND is explicitly
    truthy -- an intentional, visible operator opt-out, never a default.
    Any other explicit value (e.g. a specific internal/VPN interface IP) is
    returned as-is; this module cannot know every trusted-network topology,
    only refuse the one value that means "everyone".
    """
    load_dotenv()
    host = os.environ.get("WEB_HOST", "").strip() or DEFAULT_WEB_HOST
    if host in _PUBLIC_BIND_HOSTS:
        allow_public = os.environ.get("WEB_ALLOW_PUBLIC_BIND", "").strip().lower() in _TRUTHY
        if not allow_public:
            raise PublicBindRefusedError(
                f"WEB_HOST={host!r} would bind every interface, which ADR-0005 control 1 "
                "forbids ('the service must never listen on a public interface'). Bind a "
                "specific internal/VPN interface address instead, or set "
                "WEB_ALLOW_PUBLIC_BIND=1 to explicitly acknowledge an intentional override."
            )
    return host


# C8 AC6 (ADR-0018 SS3, singleton scheduler): env vars a deploy wrapper
# (a process manager's `numprocs`, a `gunicorn -w N` launcher, etc.) might
# plausibly set to communicate an intended worker count ahead of exec'ing
# this module. `app/web/__main__.py` itself never reads these to size
# anything -- it hardcodes a single `uvicorn.run(app, host=..., port=...)`
# call with no `workers=` kwarg, so THIS process can never spawn multiple
# uvicorn workers on its own. What this guard catches is the common
# misconfiguration signal: something upstream believes/intends N>1 workers
# for this service, which ADR-0018 forbids (the in-process 6h-timer
# scheduler is a singleton -- N separately-started worker processes would
# each run their own timer and, once C13 lands, their own sweep).
_WORKER_COUNT_ENV_VARS = ("WEB_WORKERS", "UVICORN_WORKERS", "WEB_CONCURRENCY")

_logger = logging.getLogger(__name__)


def check_singleton_scheduler_precondition() -> None:
    """ADR-0018 SS3 / C8 AC6: log a loud warning if a common worker-count env
    var is set to more than 1.

    This is a LOG-WARNING GUARD, not an enforced block -- deliberately, and
    for the same reason `worker/DEPLOYMENT.md` SS1 (RK5's bind-address
    precondition) is a documented deployment precondition rather than a
    code-enforced one: this process has no way to observe or prevent a
    SEPARATE OS process being started alongside it by an external process
    manager (e.g. `numprocs=4` in a supervisor config, or two independent
    `python -m app.web` invocations) -- only the deployment topology can
    actually guarantee "exactly one process". What this CAN see and does
    check: the common in-process signal that a launcher intends >1 worker
    for THIS service (the env vars above). Call this once at startup
    (`app/web/__main__.py`) before `uvicorn.run` -- never raises, so a
    misconfigured-but-otherwise-working deployment is not taken down by its
    own startup guard; V3/V4 verify the actual singleton precondition end to
    end (tasks.md C8 AC6).
    """
    load_dotenv()
    for var in _WORKER_COUNT_ENV_VARS:
        raw = os.environ.get(var, "").strip()
        if not raw:
            continue
        try:
            count = int(raw)
        except ValueError:
            continue
        if count > 1:
            _logger.warning(
                "app.web.startup.multi_worker_misconfiguration %s=%s: ADR-0018 SS3 requires "
                "exactly ONE web-tier worker process (the in-process 6h-timer scheduler is a "
                "singleton -- N worker processes would each run their own timer/recompute "
                "sweep). This process is starting anyway (this module's own uvicorn.run() call "
                "is hardcoded to a single process regardless of this env var), but whatever "
                "launched it with %s=%s is misconfigured per ADR-0018 -- fix the deployment "
                "topology (run exactly one worker), not this process.",
                var, raw, var, raw,
            )


def resolve_port() -> int:
    """Return the port to bind. WEB_PORT unset/invalid/non-positive falls
    back to DEFAULT_WEB_PORT rather than erroring the process out."""
    load_dotenv()
    raw = os.environ.get("WEB_PORT", "").strip()
    if not raw:
        return DEFAULT_WEB_PORT
    try:
        port = int(raw)
    except ValueError:
        return DEFAULT_WEB_PORT
    return port if port > 0 else DEFAULT_WEB_PORT
