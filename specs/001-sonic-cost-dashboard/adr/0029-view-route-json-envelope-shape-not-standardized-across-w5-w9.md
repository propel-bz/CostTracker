# ADR 0029: View-route JSON shape is inconsistent across W5-W9 (shell-envelope vs. bare); accepted
as-is for the already-built views, pinned to "bare, `/api/*`-identical" for new view work

Status: accepted — ratified 2026-07-19. Pure engineering consistency question, no product/UX
tradeoff (no tasks.md AC for any of W5-W9 mandates a specific JSON envelope shape; every ticket's
literal acceptance criteria pass under either form). Self-ratified per this project's established
precedent for no-genuine-tradeoff technical decisions (ADR-0008/0011/0016/0017/0026/0027/0028).
Supersedes nothing.

## Context

W5's and W8's developers each independently built their view route's `?format=json` output, and each
described their own choice as "the established convention" — but they chose opposite shapes:

- **W5 (`/totals`), W6 (`/orgs`), W7 (`/gaps`)** wrap the payload in a shell envelope:
  `{auth, data, job_status, nav, service, status, view, view_title}`, with the real per-view data
  nested under `data`.
- **W8 (`/allocation-rules`), W9 (`/unattributed`)** return the bare payload, byte-identical to their
  `/api/*` sibling endpoint (e.g. `GET /allocation-rules?format=json` == `GET /api/allocation-rules`).

qa-engineer independently confirmed both patterns are real, both satisfy every literal AC in their
respective tickets (none of W5-W9's acceptance criteria specify a JSON envelope shape), and flagged
this as a live architectural drift that would compound if left unresolved before more view routes are
built (e.g. W10).

## Decision

1. **The five already-built views (W5-W9) are NOT retrofitted.** Forcing W8/W9 to add an envelope (or
   W5/W6/W7 to strip theirs) would be pure rework with zero functional benefit — every ticket's actual
   acceptance criteria are already independently QA-verified PASS under its current shape, and no
   downstream ticket depends on one specific envelope shape. Consistent with this project's
   no-unrequested-refactoring discipline.
2. **New view-route work (W10 and anything built after this ADR) uses the bare, `/api/*`-identical
   shape** (W8/W9's pattern) — it is simpler, requires no envelope-maintenance burden, and gives the
   strongest possible literal reading of R18 "parity" (byte-identical, not merely equivalent-after-
   unwrapping).
3. This is recorded here so a sixth ticket doesn't independently invent a third convention, and so a
   future reader of `/totals` vs `/allocation-rules` doesn't mistake the shape difference for a bug.

## Consequences

- `/totals`, `/orgs`, `/orgs/{org_id}`, `/gaps` keep their shell-envelope JSON shape permanently
  (or until a future ticket explicitly revisits this with a real reason to change it).
- `/allocation-rules`, `/unattributed`, and W10's job-status element (if it exposes its own
  `?format=json`) return bare, `/api/*`-identical JSON.
- Any future view ticket should read this ADR before choosing a JSON shape, rather than copying
  whichever existing view route its developer happens to read first.
