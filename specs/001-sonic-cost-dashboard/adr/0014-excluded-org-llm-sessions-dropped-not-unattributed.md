# ADR 0014: An LLM session resolving to an excluded org (65/780) is dropped entirely, never
folded into unattributed spend

Status: accepted — ratified by sponsor 2026-07-18. Reconciles R5 (`accepted`, org exclusion) and
R11 (unattributed LLM spend) at a case neither fully addressed alone. Supersedes nothing.

## Context

R5 excludes orgs 65 (`trypropelai`) and 780 (`propelbz`) — Propel's own internal/test orgs —
from every cost figure and from both the numerator and denominator of every shared-pool
calculation. R11 defines unattributed LLM spend as the bucket for sessions whose `sessionId`
does not resolve to any org via `chat_sessions.org_id` — a genuine "we don't know whose this is"
gap, tracked separately so it's never silently dropped or folded into another org's total.

These two rules don't obviously compose for one real case: an LLM session whose `sessionId`
**does** resolve to `chat_sessions.org_id`, and that org **is** 65 or 780. The session isn't
unresolved — it resolved successfully, to a real, known org. It's just an org R5 says should not
appear anywhere. Folding it into "unattributed" would be inaccurate in a specific way: R11's
unattributed bucket exists to represent genuine attribution failure (a data gap), and this case is
not a data gap — the system knows exactly whose session it is. Routing it into unattributed would
inflate that figure with a different kind of thing than what it's meant to measure, and a reader
checking R11 to gauge "how much LLM spend can't be traced to a customer" would get a misleading
answer that's partly "real spend from excluded internal orgs," not attribution failure.

## Decision

An LLM session that resolves (via `chat_sessions.org_id`) to an excluded org (65 or 780) is
**dropped entirely**: it does not contribute to that org's total (already required by R5, since
65/780 never appear), and it does **not** contribute to the R11 unattributed bucket either. It is
excluded from LLM cost accounting the same way 65/780's usage is excluded from every other
category's shared-pool numerator and denominator (R5) — for consistency, not as a new rule.

## Consequences

- R11's unattributed figure represents genuine attribution failure only — sessions that resolve
  to no org at all. It is not inflated by real, identifiable spend from orgs the sponsor has
  already decided should not appear anywhere on this dashboard.
- Total LLM spend shown across all in-scope orgs plus unattributed will be less than Sonic's
  actual total Langfuse spend for the period, by whatever 65/780 generated — consistent with R5's
  existing exclusion of their usage from every other category, and not a new gap this ADR
  introduces.
- C2 (LLM compute) implements this as part of its existing session-resolution logic: after
  resolving `sessionId → org_id`, an org_id in the R5 exclusion set is treated the same as "drop,
  do not persist to any total," distinct from the "no org_id resolved" path that feeds
  `unattributed_llm`.
