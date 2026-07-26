# ADR 0026: `poc_org_cost_allocation.py` stays unmodified, intentionally outside the
enforced single-entry-point Sonic connection

Status: accepted — ratified by sponsor 2026-07-19. Scopes db-safety-auditor's "single entry
point" check (constitution rule 6) to the automated/production code path; does not weaken any
enforcement on that path. Supersedes nothing.

## Context

`db-safety-auditor`'s audit of ticket F2 found `poc_org_cost_allocation.py` opens its own raw
`psycopg2.connect()` to Sonic (in `SonicDB.__init__` and `resolve_session_to_org`), bypassing
`worker/db/sonic.py`'s enforced connection helper entirely — no session-level read-only mode, no
bounded `statement_timeout`. This was flagged as a "single entry point" failure (check #1 of the
auditor's 7-point checklist).

This finding is accurate as far as it goes, but the file's role was already settled before F2
existed: per `plan.md`'s original scoping, `poc_org_cost_allocation.py` "stays at the root
unchanged — the manual/mock reference tool it already is, superseded (not deleted) by
`batch/`+`tasks.py` for the scheduled path." It is a standalone CLI a human operator runs
deliberately and directly, never invoked by the automated worker, scheduler, or web app. The
sponsor confirmed: keep it as-is, unmodified — do not refactor it to route through
`worker/db/sonic.py`, and do not retire it.

## Decision

1. **The "single entry point" guarantee (constitution rule 6, db-safety-auditor check #1)
   applies to the automated/production code path** — everything the worker, scheduler, and web
   app actually execute unattended (`worker/db/sonic.py` and everything that calls it, per
   `sonic_source_adapters.py`'s already-completed migration). This path has exactly one entry
   point and is fully enforced.
2. **`poc_org_cost_allocation.py` is explicitly, permanently excluded from that guarantee.** It
   remains a standalone, human-operated reference/manual tool with its own unenforced connection
   code, by design — not an oversight, not a gap to close. It is never invoked by any automated
   ticket's code (F2–C14, W1–W10, V1–V4 do not import or call it).
3. **No code change is made to this file as a result of the audit.** The finding is accepted as
   an out-of-scope, known characteristic of a deliberately-separate manual tool, not a defect in
   the automated system db-safety-auditor's mandate actually covers.

## Consequences

- F2 (and constitution rule 6 generally) should be read as covering the automated path only.
  Future `db-safety-auditor` passes should not re-flag `poc_org_cost_allocation.py`'s connection
  code as a gate-blocking gap — cite this ADR instead.
- The real risk this file represents (a human operator manually running it against a
  write-capable credential with no application-level guard) is accepted, not engineered around.
  It rests on the same "trusted operator" assumption the project already accepts elsewhere (e.g.
  ADR-0005's trusted-network posture) — a human deliberately running their own reference script
  is a different risk category from an unattended automated write path, which is what
  constitution rule 6 exists to prevent.
- If `poc_org_cost_allocation.py` is ever wired into any automated path in a future sprint, this
  ADR no longer applies to that usage and the connection code must be brought into the enforced
  single entry point at that time.
