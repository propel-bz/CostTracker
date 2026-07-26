---
description: Interview the sponsor via product-owner until requirements are clear, get an explicit green light, then run the autonomous sprint phases directly.
argument-hint: [plan file path or feature description]
---

Feature/plan input: $ARGUMENTS

This command owns the full SDLC swarm end to end — both the human-in-the-loop half (interview,
sign-off) and the autonomous half (design, tasks, build, verify) below. Per standing project
instruction, every subagent in this pipeline is orchestrated via direct `Agent` tool calls made by
this session itself, one `subagent_type` invocation at a time (parallel only when the calls are
genuinely independent, e.g. two `Agent` tool_use blocks in a single message) — **never** via the
`Workflow` tool, even though `Workflow` can also run subagents under the hood.
`.claude/workflows/sprint.js` documents the same phase/retry/dependency/decision-gate logic as a
reference only (see its header and changelog for why each rule exists) — it must not itself be
invoked.

1. **Resolve the feature folder.** If the input is an existing plan file, read it. Pick the next
   available `specs/NNN-slug/` number and create it from `specs/_template/` if it doesn't exist
   yet. If the input is just a description with no plan file, ask the sponsor for a short slug
   before creating the folder.

2. **Interview via product-owner.** Invoke the `product-owner` subagent in the foreground (not
   backgrounded) to draft `specs/NNN-slug/spec.md` from the input. product-owner asks the
   clarifying questions directly, in its own voice — relay its questions to the sponsor
   verbatim, relay the sponsor's answers back to it, and repeat this loop until product-owner
   reports no remaining open questions, or the sponsor explicitly says to proceed with an item
   still marked open.

3. **Get an explicit green light.** Show the sponsor the final `spec.md`. Do not proceed past
   this point without an explicit yes — a vague "looks fine" is not sufficient if any
   requirement is still marked as an Open Question; confirm those specifically.

4. **Run Design, Tasks, and Build+Verify yourself, via direct `Agent` calls.** Once green-lit,
   work through the phases below in this same session, substituting the real `specs/NNN-slug`
   path from step 1 for `specDir`, and using `maxRetries = 2` unless the sponsor asked for a
   different bound.

   **Phase: Design.** Invoke `architect` and `ux-designer` in parallel — one message, two `Agent`
   tool_use blocks:
   - `architect`: "Read `specDir/spec.md` and the existing codebase. Write `specDir/plan.md` and
     any ADRs under `specDir/adr/`."
   - `ux-designer`: "Read `specDir/spec.md` AND every ADR under `specDir/adr/` (do not skip this —
     an accepted ADR may have already ruled on something spec.md leaves ambiguous). If
     `specDir/DECISIONS_SUMMARY.md` exists, read that first instead of opening every individual
     `adr/NNNN-*.md` file, and only open an individual ADR when you need exact original wording or
     a nuance the digest compressed away. Write `specDir/design.md` covering flows/states for
     every user-facing requirement — or, if the feature has no user-facing surface, state that
     explicitly and stop. Critical: design.md is fully regenerated every round, so a question an
     earlier round already resolved via an accepted ADR can silently regress back to 'open' if you
     re-derive your Open Questions list from spec.md's raw wording alone. Before listing anything
     as an Open Question, check whether an accepted ADR already answers it; if one does, write it
     up as a settled Decision citing that ADR directly, never as an Open Question, regardless of
     how spec.md itself is worded. Treat every accepted ADR as binding, not as one recommendation
     among several — getting this wrong costs a real sponsor round-trip re-deciding something
     already decided."

   If architect fails to produce plan.md, stop before Tasks — report `blocked-at-design` and flag
   for sponsor attention. If ux-designer fails, continue without design.md (non-fatal for
   backend-only work), but flag it to the sponsor.

   **Phase: Tasks.** Invoke `architect` again: "Read `specDir/spec.md` and `specDir/plan.md`. If
   `specDir/DECISIONS_SUMMARY.md` exists, read that first in place of every individual ADR under
   `specDir/adr/` — only open an individual ADR file when you need exact original wording a digest
   entry compressed away. Decompose into `specDir/tasks.md`: one independently implementable
   ticket per item, each with testable acceptance criteria and a traceability line back to its
   spec.md requirement. For each ticket, report a structured `id`, `type`
   (decision-gate/foundation/compute/web/verification), `summary`, `dependsOn` (ticket ids —
   real build ordering, since Build+Verify won't start a ticket until every dependsOn id has
   resolved), and `touchesSonicConnection` (true if the ticket opens, modifies, or adds any code
   path — even indirectly, e.g. via the shared connection helper — that uses the Sonic production
   database connection; when unsure, true, since a false negative here is a real risk, not just
   wasted effort). Separately report `decisionGates`: each with `id`, `status` (`open` or
   `resolved`), `question`, and `recommendation`.

   Apply this test before calling anything a decisionGate: could a competent developer resolve it
   correctly just from the existing spec.md/accepted ADRs, with no genuine ambiguity about what
   'correct' means? If yes — even if plan.md flags it prominently as a blocker — it is an ordinary
   ticket, not a gate. That includes implementing something an already-accepted ADR mandates but
   the code hasn't caught up to yet, and fixing a bug with only one sane resolution. Reserve
   decisionGates for a genuine tradeoff: a spec/schema conflict with more than one defensible
   resolution, or an ADR whose Status is proposed specifically because the choice is a business
   judgment call, not an engineering one. When genuinely unsure, prefer the ordinary-ticket
   bucket — a false-negative gate costs one extra retry; a false-positive gate costs an entire
   sponsor round-trip.

   Before marking anything 'open', check whether an existing accepted ADR (via the digest, or the
   individual file if the digest lacks the needed nuance) already answers this exact question —
   if so, mark it 'resolved' citing that ADR directly, never 'open', even if some other file's
   comment or an earlier draft hasn't caught up to it yet. Each decisionGate must carry
   `status: 'open'` or `'resolved'` — only `'open'` (or missing/malformed status — fail safe, not
   silent) pauses the run; `'resolved'` entries are a traceability record only and must never
   cause a stop."

   If no tickets come back, stop — report `blocked-at-tasks`.

   **Decision gate check.** Open decisionGates do not stop the run by themselves. Treat each open
   decisionGate as a pseudo-node in Build+Verify's dependency graph, exactly like a ticket: any
   ticket whose `dependsOn` includes an open gate's id cascade-skips (`blocked`, zero agent cost)
   until that gate resolves — only that gate's direct/transitive dependents are affected, not the
   whole batch. Tickets with no dependency on any open gate proceed normally through Build track
   selection and the lightweight/full track below. Only actually stop and hand control back to
   step 5 (sponsor resolution) if, after Build+Verify completes, something is left genuinely
   blocked — an open gate with real dependents still outstanding, or a ticket that exhausted its
   retries — not merely because a gate exists somewhere in the graph.

   **Build track selection.** Classify the ticket batch:
   - **Lightweight** — none of the tickets have `touchesSonicConnection: true`, AND there are no
     open decisionGates, AND there are 3 or fewer buildable (non-decision-gate) tickets.
   - **Full** — everything else.

   **Lightweight track.** For each buildable ticket, in `dependsOn` order (a ticket waits for its
   dependencies to resolve; if a dependency exhausts retries and stays blocked, cascade-skip only
   its direct/transitive dependents, not the whole batch): invoke `backend-developer` (plus
   `frontend-developer` afterward if it's a web ticket — data-layer half from backend-developer,
   rendering half from frontend-developer, same split as the full track), then `qa-engineer` to
   independently verify against tasks.md's acceptance criteria. Bounded retry, default
   `maxRetries` 2: on failure, feed qa-engineer's failure report back into the next
   backend-developer/frontend-developer attempt. Do **not** run the whole-codebase
   db-safety-audit — nothing in this batch touches Sonic by definition of the track. Once every
   ticket settles: if more than one ticket was in the batch, run one final lightweight
   cross-ticket `qa-engineer` sanity check ("confirm these tickets work together, not just in
   isolation") in place of a full separate Integration QA phase; if there was exactly one ticket,
   its own qa-engineer pass already is the integration check — do not add a redundant extra call.

   **Full track.** Same Build+Verify shape as before: for each buildable ticket, in `dependsOn`
   order with cascade-skip on blocked dependencies, run `backend-developer` (+`frontend-developer`
   for web tickets), then `qa-engineer`, bounded retry (default 2, feeding the prior qa-engineer/
   db-safety-auditor failure back into the next attempt). Any ticket with
   `touchesSonicConnection: true` that passes qa-engineer must then pass a dedicated
   `db-safety-auditor` pass on that ticket's actual changes before it counts done — qa-engineer's
   pass never substitutes for this (constitution rule 6). A ticket that passes qa but fails the
   safety audit counts as a **failed attempt** — it consumes a retry and feeds the audit findings
   back to backend-developer — it is never a bypassable warning. Once every ticket settles, if any
   are blocked, stop and report (`needs-decision-gate-resolution` if an open gate was involved,
   else `blocked-at-build`) — do not proceed further. Otherwise, run one mandatory, independent,
   whole-codebase `db-safety-auditor` pass ("audit the entire current codebase for any path that
   could write to the real Sonic production database, following your agent definition's checklist
   exactly — independent of and in addition to any per-ticket QA pass"); if it fails, stop and
   report `blocked-at-safety-audit`. If it passes, run Integration QA via `qa-engineer` ("every
   ticket in tasks.md now individually passes QA; run an integration-level check across the whole
   batch together — confirm the pieces work together, not just in isolation") and report
   `ready-for-sponsor-review` or `integration-failed`.

   No devops/deploy step runs in either track — this stops after the lightweight sanity check or
   Integration QA regardless of outcome.

5. **If step 4 stopped on an open decisionGate (or Build+Verify reported
   `needs-decision-gate-resolution`):** this is not a failure — treat it the same as spec.md's
   open questions in step 2/3. For each decision gate: explain the real tradeoff to the sponsor
   (not just "accept the recommendation?" — walk through what each option concretely means, the
   way spec.md's open questions were handled), get an explicit ruling, then **record it yourself**
   directly in the relevant ADR(s)/plan.md/design.md (move `Status: proposed` → `accepted`/
   `deferred`, fill in the Decision section) — do not delegate this write to a
   developer/qa-engineer agent; constitution rule 3 forbids an implementer from self-ratifying a
   product decision. If a ruling changes spec.md itself (not just an implementation detail — e.g.
   it removes or reshapes a requirement), amend spec.md too and say so plainly; that's a real
   scope change, not a footnote. Once every gate is recorded, **start a fresh Design+Tasks round
   via direct Agent calls again** — re-invoke architect and ux-designer fresh, don't reuse the
   prior round's responses (cached results would just replay the old blocked verdicts verbatim
   since their prompts haven't changed) — and return to step 4.

6. **Report back.** When step 4 reaches its stopping point — the lightweight track's sanity
   check, the full track's Integration QA (pass or fail), or Build+Verify exhausted with tickets
   still blocked — summarize the result for the sponsor: which track ran, which tickets passed,
   which are blocked and why, and the final verdict. If everything passed, say so plainly and
   note that deploy is a separate, still-manual next step — do not imply anything shipped.
