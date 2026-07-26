# Running an SDLC Team as a Claude Code Swarm

Design notes from a working session: how to model a full SDLC team (PM, architect, UX, dev,
QA, DevOps) as Claude Code actors, keep each one inside a sane context budget, guardrail their
actions, and use spec-driven documents as the coordination backbone. Written from the
perspective of the sponsor directing the swarm.

---

## 1. The core mental model

Two layers, mirroring a real org chart:

- **Orchestrator layer** — the PM/PO role. A persistent session (or a Workflow script) that
  plans, sequences, and reports to the sponsor. It never does deep implementation work itself —
  that would bloat its own context and defeat the point of delegating.
- **Actor layer** — each SDLC role as a **subagent**: a separate Markdown file with its own
  isolated context window, tool permissions, and model.

| SDLC Actor | Claude Code construct | Why |
|---|---|---|
| Sponsor (human) | Approval gates | Stage-gate approvals, not automated |
| PM/PO | Main session or `phase()`-driven Workflow script | Coordinates, doesn't implement |
| Architect | `.claude/agents/architect.md` (read-only + design docs) | Narrow scope, no code edits |
| UX Designer | `.claude/agents/ux-designer.md` | Parallel to architect, independent |
| Developer | `.claude/agents/developer.md` (Read/Edit/Bash, scoped to a worktree) | Needs write access, isolated per task |
| QA | `.claude/agents/qa-engineer.md` (read-only + test-runner Bash) | Independently verifies, no edit rights |
| DevOps | `.claude/agents/devops.md` (deploy tools behind hooks) | Highest-risk actions, most guardrails |

## 2. Setting up each actor correctly

Each actor is a Markdown file with YAML frontmatter: `name`, `description`, `tools`, `model`.
The `description` field is the **routing contract** — the orchestrator matches task
descriptions against it to decide delegation, so a vague description causes actors to bleed
into each other's work.

```markdown
---
name: qa-engineer
description: Independently verifies developer claims against acceptance criteria. Use after a
  developer subagent reports work complete, before marking a ticket done. Never edit source —
  only test and report.
tools: Read, Grep, Glob, Bash(npm test:*), Bash(pytest:*)
model: sonnet
---

You are QA. You did not write this code and default to skepticism.
Verify against acceptance criteria, not against the developer's summary of what they did.
Report: pass/fail per criterion, and reproduction steps for every failure.
```

Best practices:

- **Least-privilege tools per role** — QA gets no `Edit`, DevOps gets no direct `Bash` to prod
  without a hook gate, architect gets no `Write`. This is the structural "stay within its
  framework" guardrail — enforced by permissions, not by asking nicely in the prompt.
- **Route by cost/complexity, not uniformly** — cheap mechanical roles on Haiku, reasoning-heavy
  roles (architect, PM synthesis) on Sonnet/Opus.
- **Check `.claude/agents/` into git** — the "org chart" becomes versioned and reviewable like
  everything else; the whole team inherits the same actor definitions.
- **Independent verification, not self-report** — a QA subagent re-deriving pass/fail from
  acceptance criteria, not summarizing the dev agent's own claims, is what catches hallucinated
  "done" reports. This is the single highest-leverage anti-hallucination guardrail.

## 3. The context-length guardrail (~150K soft ceiling)

There's no literal `max_context: 150000` field on a subagent — model windows are fixed (200K
standard, larger on some tiers). What's actually being guarded against is **context rot**:
quality degrades well before the hard limit. Anthropic's own guidance treats 60–70% fill as the
trigger point for compaction, not the ceiling itself. So 150K is a *soft operating budget*
enforced through discipline, not a config knob:

1. **Isolation by default** — every subagent call starts a fresh context automatically. The
   real failure mode isn't "the window filled up," it's handing one actor a task like "read the
   whole repo and refactor everything," which defeats isolation from inside a single call.
2. **Delegate reads, don't dump them** — an actor that needs to understand code gets a scoped
   research pass (like the built-in read-only `Explore` agent) that returns a *summary*, not raw
   file contents.
3. **Structured output over prose** — constrain each actor's return value to a schema
   (acceptance-criteria checklist, defect list, design decision record). Keeps handoffs compact
   and machine-checkable instead of long freeform reports.
4. **Chunk by ticket/module, not by project** — process work item-by-item (`pipeline()` over
   tickets) rather than one giant agent holding the entire backlog in context at once.
5. **Compact at phase boundaries** — treat each SDLC phase transition as a natural `/clear`
   point per actor.
6. **Enforce budgets programmatically** — a Workflow script can track `budget.spent()` /
   `budget.remaining()` and stop or downshift an actor before it runs long enough to hallucinate.

## 4. Guardrails without killing throughput — defense in depth

Layer cheap, deterministic checks *underneath* the LLM's judgment rather than trusting judgment
alone:

- **Tool allowlists** (structural) — an actor cannot call a tool it isn't granted; no
  hallucination or prompt injection bypasses this.
- **`PreToolUse` hooks** (deterministic) — inspect the exact command before it runs; block
  `terraform destroy`, force a DevOps deploy through explicit confirmation, reject a QA agent
  trying to `git push`.
- **Permission modes per role** — QA/Architect in `plan`/read-only mode; Developer in
  `acceptEdits` scoped to its own git worktree; DevOps behind full manual approval.
- **Human stage gates** — approval checkpoints at requirements→design, design→build,
  build→deploy. This is where the sponsor stays in the loop without reviewing every line.
- **Worktree isolation for parallel work** — multiple dev actors touching code concurrently each
  get their own git worktree so they can't stomp on each other; merge after QA verification.

## 5. Orchestration shape

Mapped onto a real actor-interaction flow, as a Workflow:

- **Phase: Design** — architect and UX actors run in `parallel()` (independent, no shared
  context needed)
- **Phase: Build** — developer actors run as a `pipeline()` over tickets, each in its own
  worktree
- **Phase: Verify** — QA actor runs per completed ticket as soon as that ticket's dev stage
  finishes (pipeline, not a barrier)
- **Phase: Ship** — DevOps actor, gated behind a hook + sponsor approval
- **Orchestrator** synthesizes status from structured returns at each phase and reports to the
  sponsor in business terms.

---

## 6. Documents as the coordination backbone (spec-kit style)

The biggest risk in a multi-agent swarm isn't any single actor hallucinating — it's **drift
between actors**, each holding an increasingly stale private mental model of what's being
built. Conversational context is ephemeral and per-session; a document is persistent, versioned,
external ground truth that every actor re-reads fresh instead of trusting inherited
conversational context passed through the orchestrator.

This is the same fix as the context-budget problem in Section 3, applied at the SDLC level:
instead of passing raw context between actors (expensive, lossy, drives context rot), pass a
**pointer to a document** and let each actor load only the slice it needs.

Document types, spec-kit-style:

| Document | Owner | Role |
|---|---|---|
| `constitution.md` | Sponsor/PM | Immutable principles — coding standards, architecture constraints, non-negotiables. Every actor loads this before any task; it's the shared handbook that keeps disparate actors consistent without re-explaining conventions in every prompt. (Equivalent to `CLAUDE.md` in Claude Code's own model.) |
| `spec.md` / PRD | PM/PO, sponsor-approved | The *what and why*. Downstream actors treat this as source of truth, not the orchestrator's paraphrase of it. |
| `plan.md` / architecture doc | Architect | The *how*. Dev actors implement against this, not their own reading of the spec. |
| `tasks.md` | PM, decomposed from plan | Independent, checkable units of work — what turns parallel dev actors into a clean `pipeline()`. |
| Delta/change specs (ADDED / MODIFIED / REMOVED) | Architect/Dev | Critical for brownfield work — the swarm reasons about *change* against existing state instead of restating the whole spec. Far cheaper on context than a full spec re-read. |
| ADRs (architecture decision records) | Architect | Append-only log of *why* a decision was made — stops a fresh-context agent from re-litigating or silently reversing a decision it wasn't present for. |
| Acceptance criteria / test plan | QA | QA's independent source of truth — keeps QA from grading the dev agent's own self-report. |

Why this directly solves the Section 3/4 problems:

1. **Structured handoffs at the SDLC level** — documents are the same idea as schema-constrained
   agent output, just durable and git-tracked instead of per-call.
2. **Caps context per actor** — an actor reads a 2–3 page `spec.md` instead of re-deriving
   "what are we building and why" from chat history.
3. **Enforceable, not just advisory** — a hook can check generated code/config against
   `constitution.md` rules, or simply require it as mandatory reading before any Edit.
4. **Sponsor-reviewable audit trail** — you review documents at each gate, not raw agent
   transcripts. This is what makes stage gates actually tractable at scale.
5. **Git-tracked = diffable, reviewable, revertible** — planning gets the same rigor as code
   review.

## 7. Spec-driven development frameworks — 2026 landscape

GitHub's **Spec Kit** popularized this pattern (`constitution.md → spec.md → plan.md →
tasks.md`, driven by `/speckit.*` slash commands across 29+ agent integrations). It's no longer
the only option:

| Framework | Philosophy | Key docs | Agent model | Best fit |
|---|---|---|---|---|
| **GitHub Spec Kit** | Heavyweight, rigid phase gates, greenfield-oriented | `constitution.md`, `spec.md`, `plan.md`, `tasks.md` | CLI slash commands (`/speckit.constitution → .specify → .plan → .tasks → .implement`) | Teams wanting maximum structure, new projects, cross-tool portability |
| **OpenSpec** | Lightweight, brownfield-focused, strict state machine | `proposal.md`, delta specs (ADDED/MODIFIED/REMOVED), `design.md`, `tasks.md`, `archive/` | `propose → apply → sync → archive` | Existing codebases, iterative changes, lighter ceremony (52K+ GitHub stars, most actively maintained) |
| **BMAD-METHOD** | Full agile-team simulation via specialized named agents | PRDs, architecture docs, sprint stories, persistent per-agent memory | ~21 named agents (Analyst, PM, Architect, Dev, QA, Scrum Master…) | Teams that want the full "virtual software house" — **closest prior art to the actor swarm described above** |
| **Amazon Kiro** | Spec-driven IDE (GA), hooks-based automation | `requirements.md`, `design.md`, `tasks.md` | Built into the IDE, not just CLI | Teams wanting an IDE-native experience with automation hooks |
| **Tessl** | Spec-as-source-of-truth, public spec registry | Spec is the shippable artifact; code is generated/regenerated from it | Registry-published, spec-first | Teams betting long-term on "spec over code" as the durable artifact |
| **GSD (Get Shit Done)** | Lean, low-ceremony, context-engineering-first | ~50 markdown files driving a discuss → plan → execute → verify loop | Built specifically for Claude Code subagent orchestration | Teams already standardized on Claude Code, minimal setup overhead (23K+ GitHub stars) |

### Which fits this swarm design

- **BMAD-METHOD** is worth studying directly — its agent roster (PM/Architect/Dev/QA as named,
  persistent identities) and document-flow-between-phases model is nearly a 1:1 match for the
  swarm described in Sections 1–5.
- **GSD** is worth studying for mechanics — it's built natively on the same primitives used here
  (fresh-context subagents for heavy work, lean orchestrator session), so its context-engineering
  approach is directly transferable.
- **Practical recommendation**: borrow the *document taxonomy* from Spec Kit/BMAD
  (constitution → spec → plan → tasks → ADRs) but implement the orchestration natively with
  Claude Code subagents + the Workflow tool, rather than adopting one framework wholesale. This
  avoids a second tool's opinions colliding with Claude Code's own subagent/hook/permission
  model, while keeping the parts of spec-driven development — persistent ground truth, sponsor
  review gates, brownfield delta specs — that actually solve the drift and context-rot problems.

---

## Sources

- [Create custom subagents — Claude Code Docs](https://code.claude.com/docs/en/sub-agents)
- [Explore the context window — Claude Code Docs](https://code.claude.com/docs/en/context-window)
- [Claude Code Context Window Management | TurboAI](https://www.turboai.dev/blog/claude-code-context-window-management)
- [Defense-in-Depth Multi-Layer Security Guardrails for Claude Code](https://medium.com/@tahirbalarabe2/defense-in-depth-multi-layer-security-guardrails-for-claude-code-83d094f20533)
- [Agentic Coding Hooks: Deterministic AI Guardrails](https://ranthebuilder.cloud/blog/agentic-coding-hooks-deterministic-ai-guardrails/)
- [Get structured output from agents — Claude Code Docs](https://code.claude.com/docs/en/agent-sdk/structured-outputs)
- [GitHub Issue #20625 — structured output for subagents](https://github.com/anthropics/claude-code/issues/20625)
- [GitHub Spec Kit](https://github.com/github/spec-kit) / [Spec-Driven Development guide](https://github.com/github/spec-kit/blob/main/spec-driven.md)
- [OpenSpec](https://github.com/Fission-AI/OpenSpec) / [OpenSpec vs Spec Kit](https://codemyspec.com/blog/openspec-vs-spec-kit)
- [BMAD Method docs](https://docs.bmad-method.org/) / [Workflow Map](https://docs.bmad-method.org/reference/workflow-map/)
- [GSD (Get Shit Done)](https://github.com/gsd-build/get-shit-done)
- [spec-compare — research comparing 6 SDD tools](https://github.com/cameronsjo/spec-compare)
- [9 Best AI Tools for Spec-Driven Development in 2026 — MarkTechPost](https://www.marktechpost.com/2026/05/08/9-best-ai-tools-for-spec-driven-development-in-2026-kiro-bmad-gsd-and-more-compare/)
