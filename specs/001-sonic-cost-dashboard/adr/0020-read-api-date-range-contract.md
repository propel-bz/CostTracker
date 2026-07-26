# ADR 0020: The read-API date-range contract is month-granular and period-aligned

Status: accepted

## Context

R7 requires total cost broken down by org and cost category over a **selectable date range**,
including period-over-period change; R8 requires a per-org trend across the five categories. R18
requires every dashboard view be equivalently available as JSON, so this range contract is bound
by scripts and ad-hoc consumers, not only the UI.

ADR-0003 fixed the compute/storage unit as a **calendar month** (`cost_fact.period` = month-start)
and noted in its Consequences that this choice "shapes ... the API's range semantics and the delta
definition" — but ADR-0003 stopped there and did **not** define the read-API contract itself.
design.md flags this explicitly as unresolved: **OQ-R7-1** ("Default/initial date range on load,
and range-validation behavior. Not specified.") and **OQ-CROSS-3 / OQ-CROSS-4** (what the picker's
granularity actually is, and whether it matches the underlying computed unit). plan.md's C5 carried
this forward as only "over a date range," with no parameter contract, no validation behavior, and no
edge definition for the period-over-period delta.

Left undecided, a developer building C5 (`GET /api/costs`, `GET /api/costs/{org_id}`) must invent:
the range parameter names and types (arbitrary days vs. whole months), what a mid-month boundary
means, what an inverted/empty/malformed range returns, and how the delta is defined at the range
edges. That is exactly the "re-derive design intent" failure this plan exists to prevent, and it is
a precedent-setting, **hard-to-reverse** contract — every R18 consumer binds to it — i.e. the same
class of decision ADR-0018 established belongs in an ADR, not a tasks.md detail. It also carries a
silent-`$0` trap: a malformed range returning an empty `200` reads to a caller as "$0 everywhere,"
the project's core defect relocated to the query layer.

## Decision

The read-API date-range contract is **month-granular and period-aligned to ADR-0003's monthly
`cost_fact.period`**, not arbitrary-day:

1. **Parameters are whole calendar-month periods.** `GET /api/costs` and `GET /api/costs/{org_id}`
   accept an inclusive `from_period` / `to_period` expressed as `YYYY-MM` (equivalently a month-start
   date), matching `cost_fact.period`. There is no day-level slicing in v1.
2. **A supplied day is snapped to its enclosing month, deterministically** (e.g. `2026-07-15` →
   period `2026-07`) rather than rejected, so a script passing a real date has exactly one defined
   meaning. The snap is documented in the endpoint contract.
3. **Validation is explicit, never a silent empty result.** `from_period > to_period`, an
   unparseable value, or a range wholly outside retained history returns an explicit `400` error
   state — **never a `200` with an empty / `$0` body** (that would relocate the fabricated-`$0`
   pattern into query handling, contradicting ADR-0007 and G2). A *valid* range that simply has no
   rows yet returns each cell as `not_yet_run` (ADR-0007), which is distinct from an error and
   distinct from a real `$0`.
4. **Period-over-period delta (R7) is month-over-month between adjacent periods within the returned
   series,** computed under ADR-0007's delta-state contract: any delta with a `blocked` or
   `not_yet_run` operand is returned as a non-numeric `delta_state`, never coerced to `0`.
5. **Default range on load** (design OQ-R7-1) is the last few complete months plus the current
   month-to-date, so the dashboard is never empty and the current partial month is labeled
   month-to-date (ADR-0003). The exact number of default months is a **product-tunable display
   default, not part of the binding contract** (recommend 6); only the parameter semantics and the
   validation behavior in (1)-(4) are binding.

Sub-month granularity stays out of v1 scope. ADR-0003 already routes any future sub-monthly LLM
trend (LLM being the one continuous source) to a separate additive view, not a change to this
contract.

## Consequences

- Resolves design.md OQ-R7-1 and OQ-CROSS-3 / OQ-CROSS-4 for the read-API surface; tasks.md W2/W5/W6
  build against a fixed contract instead of inventing one per endpoint.
- Complements ADR-0003 (monthly unit) and ADR-0007 (blocked / not_yet_run / delta states);
  **reverses no prior ADR.**
- The month-aligned parameter shape is hard to reverse once R18 consumers depend on it. Adding finer
  granularity later is additive (a new endpoint or parameter); **changing the meaning of the existing
  `from_period` / `to_period` is a breaking change**, which is why the contract is recorded here
  rather than left to a task.
- **Known narrowing / risk:** R7's wording is "selectable date range," which could be read as
  permitting day- or week-level slicing on LLM (the one continuous source). This ADR narrows v1 to
  month granularity on the justification that the four manual categories only ever have monthly
  bills (ADR-0003). If the sponsor actually wants finer LLM-only granularity, that arrives as an
  additive view under a new ADR — it does not silently reinterpret this contract.
- The "malformed range -> 400, never empty 200" rule keeps the G2/SC2 honesty guarantee intact at
  the query boundary, not just at the compute boundary.
