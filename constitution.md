# Constitution

Non-negotiable principles for this project. Every actor (product-owner, architect, ux-designer,
developer, qa-engineer, devops) reads this before starting work on any feature — it's the shared
handbook that keeps six independent-context actors consistent without re-explaining conventions
in every prompt.

This file is deliberately short. Add a rule here only when it's a hard constraint that should
block work, not a style preference — those belong in each actor's own prompt.

## Non-negotiables

1. **DATABASE_SCHEMA.md is the source of truth for the data model.** No actor proposes a schema
   change that isn't reflected there first; the architect actor owns keeping it current.
2. **Secrets never get committed.** `.env` holds live credentials and is gitignored — no actor
   writes a secret value into a spec, plan, task, code file, or commit.
3. **No actor marks its own work as verified.** Developer implements and reports evidence;
   qa-engineer independently verifies; devops deploys only after qa-engineer's explicit sign-off.
4. **Every requirement must be testable.** product-owner does not finalize a spec.md requirement
   that qa-engineer couldn't write a pass/fail check against.
5. **Destructive or irreversible actions require explicit, per-run sponsor confirmation** —
   force-pushes, infra teardown, prod data changes, deploys. This is enforced structurally by
   the `PreToolUse` hook in `.claude/settings.json`, not just by actor prompts.
6. **The Sonic production database connection is read-only, always, with no exceptions.** No
   actor writes, updates, deletes, or runs DDL against Sonic prod under any circumstance. This is
   enforced at three independent layers, not by trust alone: (a) the connection helper itself
   enforces session-level read-only + a bounded `statement_timeout`; (b) `guard-prod-db-writes.sh`
   (`PreToolUse` hook) mechanically blocks any Bash command referencing the Sonic connection
   alongside write/DDL-shaped SQL; (c) `db-safety-auditor` — a dedicated, read-only-tooled actor —
   audits the whole codebase for any path to a Sonic write before a build is ever reported ready,
   independent of and in addition to qa-engineer's functional verification. A ticket touching the
   Sonic connection is not done until db-safety-auditor signs off, regardless of qa-engineer's
   verdict. The strongest guarantee — a database-role grant with no write/DDL permission at all —
   is Sonic's DBA's responsibility when provisioning the credential, not something this repo's
   code can create on its own; confirm that's true of any credential before it's used here.

## Placeholders for sponsor-defined principles

- [ ] Tech stack / language constraints (none recorded yet — add as they're decided)
- [ ] Coding style / lint standard
- [ ] Domain-specific compliance requirements (e.g. cost-allocation data handling rules, if
      applicable to this project)
- [ ] Definition of "done" beyond the acceptance-criteria check already enforced by qa-engineer

Fill these in as the project's actual conventions solidify — an empty checklist item is a
signal that a decision hasn't been made yet, not that it doesn't matter.
