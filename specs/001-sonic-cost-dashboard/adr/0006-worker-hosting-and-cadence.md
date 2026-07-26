# ADR 0006: worker hosting model — always-on, not scale-to-zero

Status: accepted — ratified by sponsor 2026-07-18. Supersedes nothing; resolves DG1 (tasks.md),
plan.md RK8.

## Context

`worker/scheduler.py` (already implemented, T16) is an in-process timer: a long-lived process
sleeps and wakes every 6 hours to enqueue `run_cost_batch`. That design is only correct if the
process is actually running continuously. `notes.md` §2.1 shows Sonic's own comparable services
(the Y1 Consumption Function App, Container Apps) run **scale-to-zero** — no traffic, no running
process. If this worker were deployed the same way, the in-process timer would simply never fire
while the process is scaled to zero: no crash, no error, no log line — R1 ("two consecutive
scheduled runs unattended, ~6h apart") and SC3 ("unattended cadence for ≥1 week") would silently
stop being true, and nobody would know until someone noticed stale numbers.

Two paths:
- **(a) Always-on host** (dedicated VM, Container App with `minReplicas=1`, or a systemd-managed
  process) — the already-built in-process scheduler is correct as-is. Zero rework. Slightly
  higher idle infra cost than scale-to-zero, since the process never spins down.
- **(b) Scale-to-zero + external trigger** — matches Sonic's own hosting pattern for other
  services, but requires cadence to be driven from outside the process (an Azure Timer Function
  or an external scheduler hitting `POST /api/refresh` every 6h) and `worker/scheduler.py`'s
  scope shrinks to just the on-demand enqueue/single-flight path — a real rework of C8.

## Decision

Adopt **(a): always-on host.** Deploy the worker as a long-lived process (Container App with
`minReplicas=1`, or equivalent) so the existing in-process scheduler is valid without
modification. Chosen over (b) for lowest rework, since the scheduler was already built to this
assumption before the conflict was discovered.

## Consequences

- No change needed to `worker/scheduler.py`'s cadence logic; C8's remaining work is limited to
  the single-flight/rate-limit guard already scoped for RK-DOS (ADR-0005 control 3).
- Idle infra cost is higher than scale-to-zero would be, for a process that is mostly asleep
  between 6-hour ticks — an accepted tradeoff for v1 given the size of the rework alternative.
- If this app is later moved to shared/scale-to-zero infra (the plan.md "later, not part of this
  build" migration path), this ADR must be revisited — the always-on assumption does not survive
  that migration silently.
- V3 (the unattended-cadence soak, SC3) may now be scheduled against this hosting model.
