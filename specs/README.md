# specs/

Document backbone for the Claude Code SDLC swarm (see `../claude_code_sdlc_swarm.md` for the
full design). One folder per feature/initiative, numbered so ordering is stable:

```
specs/
  001-example-feature/
    spec.md      <- product-owner. Sponsor sign-off required before anything downstream starts.
    design.md    <- ux-designer. Runs in parallel with plan.md once spec.md is approved.
    plan.md      <- architect. Runs in parallel with design.md once spec.md is approved.
    adr/         <- architect. One file per hard-to-reverse decision. Append-only.
    tasks.md     <- product-owner + architect, decomposed from plan.md into independent tickets.
```

## Starting a new feature

Run `/sprint <plan file path or feature description>`. That command is the durable, reusable
trigger for the flow below — it persists the *sequence* the same way this directory persists the
*documents*, so you don't have to re-specify either by hand each time:

1. Resolves/creates `specs/NNN-short-feature-name/` from `_template/`.
2. Interviews you via `product-owner` until `spec.md` has no open questions left (or you
   explicitly say to proceed with one still open).
3. Stops for your explicit green light on the final `spec.md` — nothing downstream starts
   without it.
4. Launches the `sprint` Workflow (`.claude/workflows/sprint.js`), unattended through `architect`
   + `ux-designer` in parallel → `tasks.md` decomposition. If the architect flags any ticket as a
   **decision gate** (needs a human product ruling, not code — e.g. a spec/schema conflict), the
   workflow stops itself there and `/sprint` resolves it with you the same way it resolved
   spec.md's open questions, before relaunching. Otherwise it proceeds through a
   dependency-ordered Build+Verify (`developer`/`qa-engineer` per ticket, bounded retry — default
   2 attempts — with blocked dependencies cascade-skipping their dependents instead of retrying a
   foregone conclusion) → integration QA across the whole batch once every ticket passes
   individually.
5. Reports the outcome back to you. `devops` never runs automatically — per `constitution.md`
   rule 5, deploy stays a separate, manual, later step regardless of how clean the sprint was.

The steps above are still what's happening under the hood if you want to run any of them by hand
instead (e.g. re-running just `qa-engineer` on one ticket).

## Why this exists

Every actor runs in its own isolated context window. Without a persistent document to point at,
each actor either re-derives "what are we building and why" from scratch (expensive, drifts
between actors) or inherits it secondhand through the orchestrator's paraphrase (lossy). A
`spec.md` an actor can `Read` directly is cheaper on context than either, and — because it's
plain Markdown checked in alongside the code — it's reviewable and diffable the same way code is.
