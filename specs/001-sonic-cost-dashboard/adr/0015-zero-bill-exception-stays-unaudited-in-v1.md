# ADR 0015: ADR-0012's accepted zero-measured-pool/nonzero-bill exception stays unexposed via
API/UI in v1

Status: accepted — ratified by sponsor 2026-07-18. Declines the audit-visibility extension to
ADR-0012 (`accepted`); does not change ADR-0012's allocation decision, only its visibility.
Supersedes nothing.

## Context

ADR-0012 accepted that a proxy-allocated pool with a real, nonzero bill but a genuinely-zero
measured total renders `Computed $0.00` for every org, rather than Blocking the pool — a
knowingly-accepted exception to the project's usual "never a fabricated `$0.00`" discipline,
flagged for Phase-3 reconsideration. ADR-0012 settled *what gets computed*, but explicitly left
open whether the underlying inputs (the bill amount, the measured pool total) should be exposed
anywhere a reader could reconstruct that this specific `$0.00` is the accepted exception rather
than a normal, reconciling zero.

Two options: expose both numbers via `/api/allocation-rules` or a costs-endpoint field (making the
exception auditable from the dashboard/API itself), or leave it unexposed for v1 (a reader would
need to already know ADR-0012 exists to understand why a category reads `$0.00` next to a real
invoice).

## Decision

**Keep the exception unexposed via API/UI for v1.** No new field is added to `/api/allocation-
rules`, `/api/costs`, or any other v1 endpoint to surface the raw bill total or measured pool
total for this case. The exception remains documented only in `adr/0012-...md` and `spec.md`'s
"Deferred to next sprint" section.

## Consequences

- Simpler v1 API/allocation-rules contract — no new fields, no additional query-time joins to
  pull in bill/pool-total figures that no other view needs.
- The one accepted honesty exception is not self-evident from the dashboard or API alone; a
  developer, QA engineer, or future reader investigating "why does storage read $0.00 this month
  when there's a real invoice" must know to check `adr/0012` and `spec.md`'s deferred-work list —
  it will not surface from API exploration.
- This is a deliberate tradeoff, not an oversight: the exception is already flagged for Phase-3
  reconsideration (ADR-0012), and this ADR keeps v1's scope narrow rather than building audit
  tooling for a case expected to be rare. If Phase-3 review finds this exception firing often
  enough to matter, exposing these fields is a small, additive follow-up — not blocked by
  anything decided here.
