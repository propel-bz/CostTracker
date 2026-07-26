"""Run the web skeleton under uvicorn, binding per app.web.config.

ADR-0005 control 1 ("bind to an internal-only interface... enforced at
deploy") plus ADR-0018 SS3's single-worker precondition -- this entry point
never accepts a `--workers`/host override on the command line; the only
inputs are WEB_HOST/WEB_PORT via app.web.config, so the bind decision stays
in one place and stays config-enforced rather than reintroduced ad hoc per
launch command. `uvicorn.run` below is called with no `workers=` kwarg, so
this process itself can only ever be a single uvicorn worker.

C8 AC6: `check_singleton_scheduler_precondition()` is a log-only guard for
the case a deploy wrapper sets one of the common worker-count env vars to
>1 anyway (a misconfiguration signal this process CAN observe -- see that
function's own docstring for what it cannot observe: a separate OS process
started alongside this one). This module still hosts no scheduler itself as
of C8 -- co-locating `worker.scheduler.RecomputeScheduler` inside this
process (the full ADR-0018 "one process" topology) is downstream
integration work (W3/deployment), not built here; C8 only builds the
dispatch primitive that co-located process would call.

Usage:
    python -m app.web
"""
from __future__ import annotations

import uvicorn

from app.web.config import check_singleton_scheduler_precondition, resolve_bind_host, resolve_port
from app.web.main import app


def main() -> None:
    check_singleton_scheduler_precondition()
    host = resolve_bind_host()
    port = resolve_port()
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
