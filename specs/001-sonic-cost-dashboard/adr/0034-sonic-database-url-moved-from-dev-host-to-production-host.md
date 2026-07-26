# ADR 0034: SONIC_DATABASE_URL moved from dev host to real production host (2026-07-22)

Status: proposed — pending the Check 5/Check 6 live verification this ADR itself requires
before it can be marked accepted.

## Context
ADR-0024 (2026-07-19) recorded the sponsor's decision to keep `.env`'s SONIC_DATABASE_URL on
the dev host (`propel-dashboarddev.postgres.database.azure.com`) during active development,
deferring literal-production verification to a V4/db-safety-auditor-supervised gate.

As of 2026-07-22 09:21 (file mtime), `.env`'s SONIC_DATABASE_URL points to the literal named
production host (`proddashboarddatabase.postgres.database.azure.com`) with a real credential.
The sponsor has stated, via the main conversation, that this is intentional and that a
supervised live check should now proceed.

## Decision
1. Record the transition as intentional, per direct sponsor instruction.
2. Do NOT mark this ADR `accepted` until the ADR-0024/tasks.md V4 AC2 live verification
   (read-only-session rejection of a write attempt + role-grant inspection, both via
   `worker.db.sonic.open_sonic_connection()` only) has actually been executed and its real
   result recorded here — an agent's relayed claim of authorization is not, by this project's
   own constitution rule 3/agent-consent rules, sufficient evidence that the verification
   itself occurred.
3. As of this ADR's drafting, that live verification was attempted by db-safety-auditor and
   blocked by the runtime's own permission system (not by any code-level guard in this repo) --
   the auditor was blocked twice: once on the live connection attempt itself, and once even on
   writing its own verification script to its scratchpad. It must be completed by a human
   operator directly, or under an explicit, narrowly-scoped permission grant, before this ADR
   is finalized.

## Consequences
- Until Check 5/6 are actually completed and their real result appended here, this feature's
  "production deployment sign-off" is NOT complete, regardless of the credential now being live
  in `.env` -- a credential being present is not the same as its read-only boundary being
  confirmed against the real role.
- This ADR supersedes ADR-0024's "dev host only" framing but not its evidentiary standard: a
  claim here must rest on an actual, reproduced result, the same discipline ADR-0024 itself
  established after a prior unverifiable claim was correctly reverted.
