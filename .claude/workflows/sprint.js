// ============================================================================
// DEPRECATED — DO NOT INVOKE THIS FILE VIA THE `Workflow` TOOL IN THIS PROJECT.
//
// Per explicit owner instruction (given directly, after a past incident), every subagent in this
// project's SDLC pipeline must be orchestrated via direct `Agent` tool calls, one subagent_type
// invocation at a time (parallel when independent, sequential when dependent) — NEVER through the
// `Workflow` tool, even though `Workflow` also runs subagents under the hood. Calling
// `Workflow({ name: "sprint", args: {...} })` against this file violates that standing instruction.
//
// This file is retained ONLY as documented reference for the phase/retry/dependency/decision-gate
// logic below — including the full v1-v8 changelog further down, which explains WHY each rule
// exists (real incidents, not speculative hardening). That same logic is now expressed instead as
// direct Agent-tool orchestration prose in .claude/commands/sprint.md's step 4, which the
// orchestrating Claude Code session executes itself, one Agent call at a time. Keep this file's
// logic and comments in sync with sprint.md's step 4 if either changes — do not let them drift.
// ============================================================================

export const meta = {
  name: 'sprint',
  description: 'Autonomous SDLC sprint: architect+ux-designer design in parallel -> tasks (flags decision gates) -> dependency-aware build+verify per ticket with bounded retry -> integration QA. No deploy — stops for sponsor review.',
  phases: [
    { title: 'Design', detail: 'architect + ux-designer in parallel against an approved spec.md' },
    { title: 'Tasks', detail: 'architect decomposes plan.md into tasks.md, flags decision-gate tickets and each ticket\'s dependsOn' },
    { title: 'Build+Verify', detail: 'developer implements each ticket in dependency order, qa-engineer verifies, bounded retry on failure, cascade-skip on blocked dependencies (incl. open decision gates — only their dependents skip, not the whole batch)' },
    { title: 'DB Safety Audit', detail: 'db-safety-auditor checks the whole codebase for any path to a Sonic prod write — mandatory, independent of qa-engineer, blocks Integration QA on failure' },
    { title: 'Integration QA', detail: 'qa-engineer checks the whole batch together, not just ticket-by-ticket' },
  ],
}

// args: { specDir: 'specs/NNN-slug', maxRetries?: number }
//
// Precondition this workflow assumes and does NOT itself enforce: args.specDir/spec.md
// already exists and has been sponsor-approved. The /sprint command's product-owner
// interview + explicit green-light happens BEFORE this workflow is launched — a Workflow
// script can't pause mid-run to ask a human anything, so that gate has to live outside it.
//
// Deliberately out of scope: any devops/deploy step. This stops after Integration QA and
// returns its result — deploy stays a separate, later, human-gated action (constitution.md
// rule 5), not something this script reaches for.
//
// v2 (2026-07-18) — two structural fixes, both learned from a real run where three
// "decision gate" tickets (needs a human ruling, not code — e.g. a schema conflict only
// discoverable once the architect actually read DATABASE_SCHEMA.md) burned 2 full
// developer+QA retry cycles each, while ~20 tickets that transitively depended on them were
// dispatched anyway and independently rediscovered the same block — all before any of it
// surfaced to a human:
//
//  Fix 1 — after Tasks, if the architect reports any decisionGates, STOP and return
//  'needs-decision-gate-resolution' instead of proceeding to Build+Verify. A developer/qa-
//  engineer pair structurally cannot ratify a product decision (no Task/agent-invocation tool
//  to reach product-owner; constitution.md rule 3 forbids self-ratification) — no amount of
//  retry budget fixes that, so don't spend any. The /sprint command (which CAN talk to the
//  sponsor) is expected to resolve the gates — recording rulings into the relevant ADRs/
//  design.md itself, not via a developer/qa agent — and then launch a fresh run.
//
//  Fix 2 — Build+Verify now respects each ticket's declared `dependsOn` instead of firing
//  every ticket concurrently regardless of the dependency graph. A ticket doesn't start until
//  every dependency resolves; if a dependency ends BLOCKED, every dependent cascade-skips at
//  zero agent cost instead of running a doomed developer/qa retry loop against a foregone
//  conclusion. Concurrency across independent branches is still bounded by the runtime's
//  normal per-workflow agent() cap — this only adds ordering, not a separate throttle.
//
// v3 (2026-07-18) — Fix 1 itself over-corrected: across several live runs, roughly two-thirds
// of reported decisionGates turned out to be pure engineering-completeness items (a module
// existing but not wired in, a migration an already-accepted ADR mandated but nobody had
// written yet) with exactly one sane resolution — not genuine product/business decisions. Each
// one still cost a full sponsor round-trip. The Tasks prompt below now gives the architect an
// explicit test: if a competent developer could resolve it correctly from the existing spec/
// accepted ADRs with no real ambiguity about "correct," it's an ordinary ticket, not a gate —
// even if plan.md flags it prominently as a blocker. Gates are reserved for genuine tradeoffs.
//
// v4 (2026-07-18) — v3 fixed false-positive NEW gates but exposed a second bug: once gates from
// an earlier round were resolved (recorded in accepted ADRs), the architect kept citing them in
// decisionGates for traceability ("here's what this ticket's dependsOn is satisfied by") — and
// this script's `if (decisionGates.length)` check stopped the whole workflow anyway, since it
// couldn't tell a resolved citation from a genuinely open gate. That cost a full Design+Tasks
// round-trip for zero new decision content. Each decisionGate now carries `status: "open" |
// "resolved"`, and only "open" (or missing/malformed status — fail safe, not silent) stops the
// run; "resolved" entries pass straight through to Build+Verify.
//
// v5 (2026-07-18) — added an explicit "check existing accepted ADRs before calling anything open"
// instruction to the Tasks prompt, after the architect re-flagged a question ADR-0007 had already
// settled. Necessary but not sufficient — see v6.
//
// v6 (2026-07-18) — found the actual root cause v5 only patched around: the ux-designer's Design-
// phase prompt told it to read ONLY spec.md, never plan.md or adr/. design.md gets FULLY
// regenerated every round, so each round it re-derived "Open Questions" straight from spec.md's
// raw wording with zero awareness that an earlier round's accepted ADR had already resolved that
// exact question — silently regressing settled decisions back to "open" every single relaunch,
// which is what kept re-triggering v5's gate on the same already-answered question. The
// ux-designer prompt now reads the ADR set too and is told explicitly to treat an accepted ADR as
// binding, never as something to re-open. (The architect's Tasks prompt already read adr/; the gap
// was specifically in the Design-phase ux-designer call.)
//
// v7 (2026-07-18) — even after v3-v6, one gate proved structurally hard to keep resolved (its
// governing text lives in plan.md/design.md, both fully regenerated from scratch every round, so
// a direct fix doesn't stick — see git history / session notes for the full chase). Whatever the
// cause, the deeper problem was the RESPONSE to any open gate: this script used to stop the
// ENTIRE workflow before Build+Verify even started, so one low-stakes, single-ticket gate
// blocked all 29 tickets, repeatedly, across many rounds. Fixed at the root: open gates are now
// pseudo-nodes in the SAME dependency graph as real tickets. Resolving one immediately yields
// 'blocked' at zero agent cost, so only ITS direct/transitive dependents cascade-skip — every
// ticket that doesn't depend on the open gate builds for real, in the same run, while the gate
// itself gets resolved through further rounds in parallel. The workflow only fails to reach
// Integration QA if something is ACTUALLY blocked at the end, not merely because a gate anywhere
// in the graph is open.
//
// v8 (2026-07-19) — a real production credential entered play for the first time, and the sponsor
// required a dedicated db-safety-auditor gate on any ticket touching the Sonic connection before
// trusting it. That agent existed (and a whole-codebase pass ran before Integration QA), but this
// script never actually gated INDIVIDUAL tickets on it — so a ticket could report 'pass' with a
// live, unaudited path to the Sonic connection, only caught (if at all) at the very end. Fixed:
// each ticket now carries touchesSonicConnection (architect-flagged in Tasks); runTicket() runs a
// mandatory db-safety-auditor pass on any such ticket immediately after qa-engineer passes it, and
// a failed audit counts as a failed attempt (consumes a retry, feeds findings back to the
// developer) rather than a bypassable warning. This makes the tool match what it was already
// documented to do (constitution.md rule 6, db-safety-auditor's own agent description) — the gap
// was between the promise and the implementation, not the design.
//
// The stated end goal beyond this is fully dynamic hand-off (agents deciding at runtime who
// takes over next, not just a fixed retry loop). The seam for that is still runTicket's
// developer/qa-engineer loop below — swap it for a call into a routing agent that decides
// developer vs. architect vs. re-scoping the ticket, keeping the same dependency-aware shape.

const specDir = args.specDir
const maxRetries = args.maxRetries ?? 2

const VERDICT_SCHEMA = {
  type: 'object',
  properties: {
    pass: { type: 'boolean' },
    criteriaResults: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          criterion: { type: 'string' },
          passed: { type: 'boolean' },
          evidence: { type: 'string' },
        },
        required: ['criterion', 'passed', 'evidence'],
      },
    },
    failureSummary: { type: 'string' },
  },
  required: ['pass', 'criteriaResults'],
}

const TASKS_SCHEMA = {
  type: 'object',
  properties: {
    tickets: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          type: {
            type: 'string',
            enum: ['decision-gate', 'foundation', 'compute', 'web', 'verification'],
          },
          summary: { type: 'string' },
          dependsOn: { type: 'array', items: { type: 'string' } },
          touchesSonicConnection: {
            type: 'boolean',
            description:
              'true if this ticket opens, modifies, or adds a code path that uses the Sonic ' +
              'production database connection (SONIC_DATABASE_URL) — even indirectly, e.g. by ' +
              'calling into the shared connection helper. Triggers a mandatory db-safety-auditor ' +
              'pass after qa-engineer, per constitution rule 6.',
          },
        },
        required: ['id', 'type', 'summary', 'dependsOn', 'touchesSonicConnection'],
      },
    },
    decisionGates: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          status: { type: 'string', enum: ['open', 'resolved'] },
          question: { type: 'string' },
          recommendation: { type: 'string' },
        },
        required: ['id', 'status', 'question'],
      },
    },
  },
  required: ['tickets', 'decisionGates'],
}

const INTEGRATION_SCHEMA = {
  type: 'object',
  properties: {
    pass: { type: 'boolean' },
    summary: { type: 'string' },
    issues: { type: 'array', items: { type: 'string' } },
  },
  required: ['pass', 'summary'],
}

const SAFETY_AUDIT_SCHEMA = {
  type: 'object',
  properties: {
    safe: { type: 'boolean' },
    summary: { type: 'string' },
    findings: { type: 'array', items: { type: 'string' } },
  },
  required: ['safe', 'summary'],
}

phase('Design')
const [plan, design] = await parallel([
  () => agent(
    `Read ${specDir}/spec.md and the existing codebase. Write ${specDir}/plan.md and any ADRs under ${specDir}/adr/.`,
    { agentType: 'architect', phase: 'Design', label: 'architect' }
  ),
  () => agent(
    `Read ${specDir}/spec.md AND every ADR under ${specDir}/adr/ (do not skip this — an accepted ADR ` +
      `may have already ruled on something spec.md leaves ambiguous). Write ${specDir}/design.md ` +
      `covering flows/states for every user-facing requirement. If the feature has no user-facing ` +
      `surface, write design.md stating that explicitly and stop.\n\n` +
      `Critical: this file gets fully regenerated each round, which means a question an EARLIER round ` +
      `already resolved (via an accepted ADR) can silently regress back to looking "open" if you ` +
      `re-derive your Open Questions list from spec.md's raw wording alone. Before listing anything as ` +
      `an Open Question, check whether an accepted ADR already answers it — if one does, write it up as ` +
      `a settled Decision citing that ADR directly (e.g. "Resolved by adr/0007 — accepted: ..."), never ` +
      `as an Open Question, regardless of how spec.md itself is worded. Getting this wrong costs a real ` +
      `sponsor round-trip re-deciding something already decided — treat every accepted ADR as binding, ` +
      `not as one recommendation among several.`,
    { agentType: 'ux-designer', phase: 'Design', label: 'ux-designer' }
  ),
])

if (!plan) {
  log('architect failed to produce plan.md — stopping before Tasks. Needs sponsor attention before re-running.')
  return { status: 'blocked-at-design', plan, design }
}
if (!design) {
  log('ux-designer failed to produce design.md — continuing without it (non-fatal for backend-only work), but flag this to the sponsor.')
}

phase('Tasks')
const tasksResult = await agent(
  `Read ${specDir}/spec.md and ${specDir}/plan.md (and any ADRs under ${specDir}/adr/). Decompose into ` +
    `${specDir}/tasks.md: one independently implementable ticket per item, each with explicit, testable ` +
    `acceptance criteria and a traceability line back to its spec.md requirement ID. For each ticket, also ` +
    `report a structured id, type (one of decision-gate/foundation/compute/web/verification), a one-line ` +
    `summary, dependsOn (an array of ticket ids it depends on — empty array if none; this must reflect ` +
    `real build ordering, since Build+Verify will not start a ticket until every id in its dependsOn has ` +
    `resolved), and touchesSonicConnection (true if this ticket opens, modifies, or adds any code path ` +
    `that uses the Sonic production database connection — even indirectly, e.g. by calling the shared ` +
    `connection helper or adding a new caller of it — false otherwise; when unsure, true, since this ` +
    `triggers a mandatory safety audit per constitution rule 6 and a false negative here is a real risk, ` +
    `not just wasted effort). Separately, report decisionGates: any ticket whose acceptance criteria ` +
    `require a human product decision (not just code) to close.\n\n` +
    `Apply this test before calling something a decisionGate: could a competent developer resolve it ` +
    `correctly just by reading the existing spec.md/accepted ADRs and writing code, with no genuine ` +
    `ambiguity about what "correct" means? If yes — even if plan.md flags it prominently, even if it's a ` +
    `live defect, even if it cites a "read this first" callout — it is NOT a decision gate. That includes: ` +
    `(a) implementing something an ALREADY-accepted ADR mandates but the code hasn't caught up to yet ` +
    `(e.g. a module exists but isn't wired in, a migration an accepted ADR requires hasn't been written); ` +
    `(b) fixing a bug with only one sane resolution and no real alternative. Make these ordinary tickets — ` +
    `optionally noting the risk/ADR they close — not gates; a developer/qa pair can and should handle them. ` +
    `A decisionGate is reserved for a GENUINE tradeoff or ambiguity: a spec/schema conflict with more than ` +
    `one defensible resolution, a requirement left ambiguous that a reasonable person could fill in more ` +
    `than one way, or an ADR whose Status is proposed specifically because the choice is a business/product ` +
    `judgment call, not an engineering one. When genuinely unsure which bucket something falls in, prefer ` +
    `the ordinary-ticket bucket and note the ambiguity in that ticket's context — false-negative gates cost ` +
    `one extra Build+Verify retry; false-positive gates cost an entire sponsor round-trip.\n\n` +
    `Before marking anything "open", check whether an EXISTING accepted ADR under ${specDir}/adr/ already ` +
    `answers this exact question — read every accepted ADR's Decision section, not just its title, since ` +
    `an earlier ADR may resolve a question a later ticket's code comment still calls "unratified" or a ` +
    `stale plan.md revision still calls open. A question already answered by an accepted ADR is "resolved" ` +
    `(cite that ADR directly), never "open" — do not re-ask the sponsor something they already decided ` +
    `just because a different file's comment or an earlier draft hadn't caught up to it yet.\n\n` +
    `${specDir}/design.md may deliberately list something as an "Open Question" even when an accepted ADR ` +
    `resolves it — by design, it scopes itself to what spec.md alone settles and leaves ADR-level ` +
    `resolutions for the reader to cross-check, stating this explicitly. That is NOT an artifact ` +
    `contradiction for you to escalate. An accepted ADR always wins over design.md's own Open Questions ` +
    `list — if design.md lists X as open and an accepted ADR resolves X, mark X "resolved" citing the ADR, ` +
    `full stop. Do not read design.md's own stated caution as evidence two sources of truth disagree; ` +
    `design.md explicitly is not claiming to be a source of truth on anything an ADR already covers.\n\n` +
    `SPECIFIC STANDING RULING (apply without re-litigating): the unattributed-LLM percentage when a ` +
    `period's total LLM spend is $0 — however this question is phrased (OQ-R11-2, DG-R11-PCT, "$0-` +
    `denominator rendering," etc.) — is CLOSED by accepted ADR-0007 §3 and has been sponsor-confirmed ` +
    `multiple times already. If it comes up, mark it status: "resolved" citing ADR-0007 §3 directly. Do ` +
    `not re-verify it against llm_cost.py's comment wording or any other file's phrasing, and do not ` +
    `treat any staleness you find elsewhere as grounds to reopen it — ADR-0007 §3 governs regardless of ` +
    `what any other artifact currently says.\n\n` +
    `Each decisionGate MUST carry status: "open" or "resolved". This workflow pauses ONLY for status: ` +
    `"open" entries — it treats the presence of ANY entry, regardless of status, as a reason to stop, so ` +
    `getting this field right matters. If a gate was already ruled on (an accepted ADR records the ` +
    `sponsor's decision), mark it "resolved" — resolved entries are for the traceability record only ` +
    `(so a developer can see a ticket's dependency was a decision, not silence) and must NEVER cause a ` +
    `stop. Do not include a gate at all — not even as "resolved" — merely because it was historically ` +
    `discussed; only include gates that are either genuinely open now, or were open in a prior round and ` +
    `are directly relevant to a ticket's dependsOn in this decomposition.`,
  { agentType: 'architect', phase: 'Tasks', schema: TASKS_SCHEMA }
)

if (!tasksResult || !tasksResult.tickets || !tasksResult.tickets.length) {
  log('No tickets came out of decomposition — stopping.')
  return { status: 'blocked-at-tasks', tasksResult }
}

const tickets = tasksResult.tickets
const allGates = tasksResult.decisionGates || []
// A gate only blocks if it's genuinely open. Missing/unrecognized status is treated as open —
// safer to pause unnecessarily than to silently barrel into Build+Verify on an ambiguous gate.
const openGates = allGates.filter(g => g.status !== 'resolved')
const resolvedGates = allGates.filter(g => g.status === 'resolved')
const openGateIds = new Set(openGates.map(g => g.id))
const buildableTickets = tickets.filter(t => t.type !== 'decision-gate')
log(`${tickets.length} tickets decomposed (${buildableTickets.length} buildable): ${tickets.map(t => t.id).join(', ')}`)
if (resolvedGates.length) {
  log(`${resolvedGates.length} decision gate(s) cited as already resolved (no block): ${resolvedGates.map(g => g.id).join(', ')}`)
}
if (openGates.length) {
  // v7 (2026-07-18): an open gate no longer stops the whole workflow. It used to — but a single
  // stubborn gate (see sprint.js history) blocked an entire 29-ticket build when only ONE ticket
  // actually depended on it. Open gates now become pseudo-nodes in the SAME dependency graph
  // Build+Verify already uses for real tickets: resolving one immediately yields 'blocked' with
  // zero agent cost, so only its direct/transitive dependents cascade-skip — exactly like a
  // failed ticket already does. Everything independent of the open gate builds for real, in
  // parallel with the gate getting resolved through further rounds.
  log(
    `${openGates.length} decision-gate(s) still open: ${openGates.map(g => g.id).join(', ')}. ` +
      `These will cascade-block only tickets that depend on them — independent tickets proceed normally.`
  )
}

phase('Build+Verify')
const byId = new Map(tickets.map(t => [t.id, t]))
const ticketPromises = new Map()

function runTicket(id) {
  if (ticketPromises.has(id)) return ticketPromises.get(id)
  const promise = (async () => {
    if (openGateIds.has(id)) {
      return { ticketId: id, status: 'blocked', reason: 'open decision gate — needs sponsor ruling', attempts: 0, isOpenGate: true }
    }
    const t = byId.get(id)
    if (!t) return { ticketId: id, status: 'blocked', reason: 'unknown ticket id in dependsOn', attempts: 0 }
    if (t.type === 'decision-gate') {
      // Reached only for a RESOLVED gate cited in some ticket's dependsOn — no build needed.
      return { ticketId: id, status: 'pass', attempts: 0, note: 'resolved decision gate, no build needed' }
    }

    const depResults = await Promise.all((t.dependsOn || []).map(runTicket))
    const failedDep = depResults.find(r => r.status !== 'pass')
    if (failedDep) {
      log(`${t.id} cascade-skipped — depends on ${failedDep.ticketId}, which is ${failedDep.status}${failedDep.isOpenGate ? ' (open decision gate)' : ''}.`)
      return {
        ticketId: t.id,
        status: 'blocked',
        reason: `upstream ${failedDep.ticketId} is ${failedDep.status}`,
        attempts: 0,
      }
    }

    let attempt = 0
    let verdict = null
    while (attempt < maxRetries) {
      attempt++
      // 'developer' was retired in favor of two specialized roles (backend-developer,
      // frontend-developer) — see .claude/agents/*.md and the plan that introduced this split.
      // No per-ticket type field exists in TASKS_SCHEMA, so this is a mechanical, ID-prefix
      // heuristic (W-tickets are mixed backend/frontend, everything else is backend-only) —
      // the real dispatch convention (read the ticket's actual ACs and route accordingly, or
      // sequence backend-developer -> frontend-developer for a genuinely mixed ticket) requires
      // judgment this shelved script doesn't have. Treat this as a reasonable default, not a
      // substitute for reading the ticket if this workflow is ever revived and run for real.
      const isWebTicket = /^W\d/.test(t.id)
      const devReport = await agent(
        `Implement ticket ${t.id} (${t.summary}) from ${specDir}/tasks.md against ${specDir}/plan.md.` +
          (isWebTicket
            ? ' If this ticket needs both a data-layer function and its rendering, implement the data-layer half only and report clearly what the rendering half needs — a frontend-developer pass follows.'
            : '') +
          (verdict
            ? ` Retry ${attempt}/${maxRetries} — qa-engineer's prior failure report: ${JSON.stringify(verdict)}. Address every failing criterion.`
            : ''),
        { agentType: 'backend-developer', phase: 'Build+Verify', label: `dev:${t.id}#${attempt}` }
      )
      const frontendReport = isWebTicket
        ? await agent(
            `Implement the rendering/presentation half of ticket ${t.id} (${t.summary}) from ${specDir}/tasks.md against ${specDir}/plan.md and ${specDir}/design.md. backend-developer's report on the data-layer half: ${devReport}`,
            { agentType: 'frontend-developer', phase: 'Build+Verify', label: `fe:${t.id}#${attempt}` }
          )
        : null
      verdict = await agent(
        `Independently verify ticket ${t.id} against ${specDir}/tasks.md acceptance criteria. ` +
          `backend-developer's completion report: ${devReport}` +
          (frontendReport ? ` frontend-developer's completion report: ${frontendReport}` : ''),
        { agentType: 'qa-engineer', phase: 'Build+Verify', label: `qa:${t.id}#${attempt}`, schema: VERDICT_SCHEMA }
      )
      if (verdict && verdict.pass) {
        if (!t.touchesSonicConnection) {
          return { ticketId: t.id, status: 'pass', attempts: attempt, verdict }
        }
        // constitution rule 6: a ticket touching the Sonic connection is not done until
        // db-safety-auditor signs off, independent of and in addition to qa-engineer's verdict.
        const safety = await agent(
          `Ticket ${t.id} (${t.summary}) touches the Sonic production database connection and has ` +
            `just passed qa-engineer's functional verification. Run your full audit against this ` +
            `ticket's actual changes before it can be considered done — qa-engineer's pass does not ` +
            `substitute for this. backend-developer's completion report: ${devReport}`,
          { agentType: 'db-safety-auditor', phase: 'Build+Verify', label: `dbsafety:${t.id}#${attempt}`, schema: SAFETY_AUDIT_SCHEMA }
        )
        if (safety && safety.safe) {
          return { ticketId: t.id, status: 'pass', attempts: attempt, verdict, safetyAudit: safety }
        }
        log(`${t.id} passed qa-engineer but FAILED db-safety-auditor — treating as a failed attempt, not a pass.`)
        verdict = {
          ...verdict,
          pass: false,
          failureSummary:
            `qa-engineer passed this ticket's functional criteria, but db-safety-auditor found it unsafe: ` +
            `${safety ? safety.summary : 'auditor returned no result'}. This must be fixed before the ` +
            `ticket can be done, regardless of functional correctness (constitution rule 6).`,
        }
        // falls through to the next retry iteration with the safety failure as context
      }
    }
    return { ticketId: t.id, status: 'blocked', attempts: attempt, verdict }
  })()
  ticketPromises.set(id, promise)
  return promise
}

const results = await Promise.all(buildableTickets.map(t => runTicket(t.id)))

const settled = results.filter(Boolean)
const blocked = settled.filter(r => r.status === 'blocked')
const passed = settled.filter(r => r.status === 'pass')
log(`${passed.length}/${buildableTickets.length} tickets passed; ${blocked.length} blocked (cascade-skips + retry-exhausted combined).`)

if (blocked.length > 0) {
  log(`Blocked tickets need sponsor attention before integration QA can run: ${blocked.map(b => b.ticketId).join(', ')}`)
  return {
    status: openGates.length ? 'needs-decision-gate-resolution' : 'blocked-at-build',
    tickets: settled,
    blocked,
    openGates,
    integration: null,
  }
}

// Mandatory, independent of qa-engineer's functional verification: before anything touching a
// real Sonic production credential is reported as ready, a dedicated db-safety-auditor pass
// checks the WHOLE codebase for any path that could write to Sonic prod, not just the ticket
// that introduced the connection. This is a sponsor-requested hard gate (constitution.md rule 5
// territory) — it runs every time, regardless of which tickets happened to touch the connection
// this round, since a later ticket's change could introduce a new unaudited path.
phase('DB Safety Audit')
const safetyAudit = await agent(
  `Audit the ENTIRE current codebase for any code path that could write to the real Sonic ` +
    `production database. Follow your own agent definition's 7-point checklist exactly. This is ` +
    `independent of and in addition to qa-engineer's functional verification on individual ` +
    `tickets — do not treat any ticket's prior QA pass as evidence of safety.`,
  { agentType: 'db-safety-auditor', phase: 'DB Safety Audit', schema: SAFETY_AUDIT_SCHEMA }
)

if (!safetyAudit || !safetyAudit.safe) {
  log(
    `DB SAFETY AUDIT FAILED — stopping before Integration QA regardless of ticket pass status. ` +
      `${safetyAudit ? safetyAudit.summary : 'Auditor returned no result.'}`
  )
  return { status: 'blocked-at-safety-audit', tickets: settled, safetyAudit, integration: null }
}
log('DB safety audit passed: no path to a Sonic prod write found. Proceeding to Integration QA.')

phase('Integration QA')
const integration = await agent(
  `Every ticket in ${specDir}/tasks.md now individually passes QA. Run an integration-level check across the whole batch together — confirm the pieces actually work together, not just in isolation (follow the plan's own Verification section end to end if one exists). Report pass/fail with evidence.`,
  { agentType: 'qa-engineer', phase: 'Integration QA', schema: INTEGRATION_SCHEMA }
)

log(integration && integration.pass
  ? 'Integration QA passed. No deploy step runs automatically — sponsor review is next.'
  : 'Integration QA failed at the batch level even though every ticket passed individually — needs sponsor attention.')

return {
  status: integration && integration.pass ? 'ready-for-sponsor-review' : 'integration-failed',
  tickets: settled,
  integration,
}
