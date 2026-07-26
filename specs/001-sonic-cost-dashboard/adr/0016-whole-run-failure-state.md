# ADR 0016: A whole-run (not per-cell) failure renders as an explicit "last run failed"
state, never blank or a stale "succeeded"

Status: accepted — ratified 2026-07-18. Applies R2/G2's already-accepted honesty principle
("never a fabricated or missing signal standing in for an unknown state") and R12's already-
accepted job-status requirement to a case neither spelled out explicitly. No genuine tradeoff
exists between the candidate readings, so this did not require a full sponsor round — same
category as ADR-0008/0011, self-ratified and disclosed rather than escalated. Supersedes nothing.

## Context

R4 covers *isolated* per-cell failures (one org/category's source fails; the run still completes
and reports every other cell normally) — already settled. Neither `spec.md` nor any ADR addresses
the different case of the *entire scheduled or on-demand run* failing outright (e.g. the process
crashes, the app-owned datastore is unreachable, an unhandled exception aborts the run before any
cells are processed). `job_run.status` already models `running|succeeded|failed` as a column, but
no UI/API treatment of the `failed` value is defined — R12 only specifies that a single overall
status and last-completion timestamp must be visible, not what "failed" looks like when it
happens.

Left undefined, a developer would have to invent the vocabulary, which risks landing on a UX that
quietly contradicts the project's core mandate: showing a blank status, or leaving the last
*successful* run's timestamp displayed with no indication the most recent attempt failed, would
be functionally identical to the fabricated-`$0.00` problem this project exists to eliminate —
just at the job level instead of the cell level. There isn't a genuine alternative reading worth
weighing against that: G2 already mandates "never a fabricated ... standing in for missing data,"
and R12 already mandates a single overall status be visible. A whole-run failure is a case where
"the data reflects nothing new" — the honest treatment is forced by principles already approved,
not a fresh product choice.

## Decision

When a run's `job_run.status` is `failed`:

1. The job-status element (R12) renders an explicit, unambiguous failed state — e.g. "Last run
   failed at `<timestamp>`" — never a blank field, never the previous successful run's timestamp
   presented as if it were current.
2. The failed state's copy points the viewer toward the cost-gaps view (R9) for detail on what's
   currently blocked, keeping the failure indicator itself simple (per-cell/per-source detail
   stays R9's job, consistent with R12's "single overall status, not a per-connector breakdown").
3. This applies identically to the JSON API (`GET /api/job-status`) and the UI, per the existing
   R18 parity principle — a script consumer sees the same `failed` state a browser viewer does.

## Consequences

- W10 (job status element) and the `job_run` persistence layer (already storing `status`) need no
  schema change — this ADR defines only the rendering/copy contract for a state the schema already
  represents.
- Closes the last open item from this decomposition round without needing a sponsor round-trip;
  disclosed here so it can be overridden if there's a reason to want different failure copy than
  the minimal "last run failed at `<ts>`, see gaps view" default.
