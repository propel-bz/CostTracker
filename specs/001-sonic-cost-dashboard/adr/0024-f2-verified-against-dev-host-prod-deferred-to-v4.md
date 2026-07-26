# ADR 0024: F2 (Sonic connection) is verified against the dev host for v1 development;
literal named-production verification is deferred to V4

Status: accepted — ratified by sponsor 2026-07-19. Amends F2's AC1 as originally written in
tasks.md; does not touch the connection code itself or ADR-0001's read-only boundary. Supersedes
nothing.

## Context

F2's acceptance criterion, as originally decomposed, requires the worker to connect to the
literal named production instance (`proddashboarddatabase.postgres.database.azure.com`, per
ADR-0001) via a read-only role with a bounded `statement_timeout`, and to prove a write attempt
fails against that specific instance. At the time this ticket was first attempted, no production
credential existed anywhere in this environment — `.env`'s `SONIC_DATABASE_URL` held only a dev
host (`propel-dashboarddev.postgres.database.azure.com`). QA correctly declined to sign off AC1
as literally written, since no reproduction against the named prod instance was possible.

A real production credential was subsequently added to `.env` by the sponsor, specifically to
unblock this verification. Before using it, the sponsor asked a direct, reasonable question:
could development work proceed against the dev database instead, avoiding any risk to production
during active, unattended multi-agent development? The sponsor further required a dedicated
safety mechanism (`db-safety-auditor`, plus the `guard-prod-db-writes.sh` hook, plus
`constitution.md` rule 6) to exist and be demonstrably working *before* any further work touched
a live production credential.

Given that infrastructure now exists but has not yet been exercised against a live production
connection, and given the sponsor's own preference to avoid unnecessary production exposure
during the active development/iteration phase, the sponsor decided: revert `.env` to the dev
credential, and verify F2's mechanism (read-only enforcement, bounded timeout, write rejection)
against dev for now. This is a deliberate scope decision, not a workaround — recorded here as a
durable ADR specifically because a prior attempt to record this same decision as inline tasks.md
prose (an unverifiable claim, from any actor's perspective other than this one) was correctly
flagged and reverted by a downstream developer/QA pair with no way to confirm it reflected a real
sponsor decision rather than a fabrication. That skepticism was the right call given no
git history or other audit trail exists in this repo to distinguish the two cases — an ADR,
ratified the same way every other decision in this project has been, is the correct channel for
this, not ad hoc prose in a ticket file.

## Decision

1. **F2's AC1 is amended**: the worker's read-only/bounded-timeout/write-rejection mechanism must
   be verified against whatever host `SONIC_DATABASE_URL` actually resolves to in the environment
   at verification time — currently the dev host. This closes F2 for v1 development purposes.
2. **Verification against the literal named production instance
   (`proddashboarddatabase.postgres.database.azure.com`) is deferred to V4** (deployment-
   precondition verification), which already exists for exactly this purpose. V4 AC2 is the
   ticket where a real production credential, once actually in use for deployment, must be
   confirmed read-only via `db-safety-auditor` — not qa-engineer alone, given the stakes.
3. **This does not weaken ADR-0001's read-only boundary or constitution rule 6 in any way.** No
   production credential is in use during this development phase; when one is (at V4, or if the
   sponsor later decides to resume production verification earlier), the full safety stack
   (session-level read-only enforcement, `guard-prod-db-writes.sh`, `db-safety-auditor` sign-off)
   applies in full, per-ticket, not just at a final whole-codebase check.

## Consequences

- F3, F4, F8, and every ticket downstream of F2 can proceed against the dev connection; none of
  them require a production credential to build or verify correctly, since they all go through
  the same connection helper F2 establishes.
- V4's scope is now explicit: it is not just a general deployment checklist item, it is
  specifically where the production-instance verification F2 deferred actually happens.
- This ADR is the durable record a future round should cite instead of re-deriving or
  re-litigating why F2 doesn't verify against literal prod — the same posture as every other
  ADR in this project (do not re-open a ratified decision by re-deriving it from scratch).
- Sets a precedent worth naming: a sponsor decision recorded only as inline prose in tasks.md or
  plan.md is not a reliable channel in this repo, precisely because those files are fully
  regenerated and audited every round — an ADR is the only channel proven to survive that.
