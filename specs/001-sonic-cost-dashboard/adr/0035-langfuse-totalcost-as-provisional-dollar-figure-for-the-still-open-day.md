# ADR 0035 — Langfuse's own `sum(totalCost)` is reused as a *provisional* dollar figure for exactly one narrow case: a vendor whose Admin Cost API structurally cannot report the current, still-open UTC day

Status: accepted — architect decision 2026-07-22 (spec 003, post-BC4). Records a narrow, deliberate,
labeled, self-correcting **exception** to ADR-0032 §1/§4 and to the pattern ADR-0033 retired for the general
case. Append-only. **This ADR does NOT supersede or reverse ADR-0032 or ADR-0033** — their general decision
stands in full and was re-verified; this ADR exists so a future reader of 0032/0033 does not wrongly conclude
that Langfuse's `totalCost` is *never* used as a dollar figure again. Governs tasks.md ticket **BC8**.
References ADR-0031 (daily grain / dual cadence — the "still-open day" only exists because `llm` went day-
grain), ADR-0007 (unattributed/LLM is Blockable when Langfuse is down), ADR-0014 (excluded-org sessions
dropped). Continues the shared, append-only ADR sequence after ADR-0034.

## Context

ADR-0032 and ADR-0033 deliberately demoted Langfuse's `sum(totalCost)` from *the dollar figure* for `llm` to
a *per-vendor proxy splitter*:

- ADR-0032 §1: "The vendor Admin Cost API total is the real-dollar numerator ... Langfuse's `sum(totalCost)`
  is **no longer** the dollar source of record for `llm`."
- ADR-0032 §4: if the proxy is missing, a vendor's real total is "**never** silently even-split across orgs"
  (SC5); a Langfuse estimate is never substituted for a real total (§3).
- ADR-0033 spent its whole effort converting Langfuse's `totalCost` into a proxy-share input, not a dollar.

Read literally and out of context, all three read as "Langfuse's `totalCost` is never used as a dollar figure
anywhere, ever again." That reading is now **incorrect in one narrow case**, and that mismatch — an
undocumented reintroduction of a retired pattern — is the reason this ADR exists (the behavior had shipped
without one; process gap found by qa-engineer).

The new fact that forces the exception, confirmed live 2026-07-22:

- **Anthropic's Admin Cost Report API (`bucket_width=1d`) structurally cannot report on the current,
  still-open UTC day.** It always returns HTTP 400 until that day has closed. This is *permanent for that
  day* and perfectly understood — it is a known, reasoned-about vendor limitation, **categorically different
  from a transient or unknown failure** (auth error, network drop, outage, rate limit, reconciliation
  mismatch). `app/compute/anthropic_cost.py::day_report` raises a dedicated
  `VendorDataNotYetAvailableError` (a subclass of that module's `VendorReportError`) *only* from this
  pre-network-call guard.
- On the still-open day there is **no real Admin total to apportion** — ADR-0032's numerator does not yet
  exist. The default behavior (ADR-0032 §3) would Block that vendor's whole `llm` slice for the day. But we
  already hold a real, if less authoritative, signal: Langfuse's own per-session `totalCost` for that
  vendor's models today. Blocking it throws away information for a limitation we fully understand, rather
  than an unknown fault.

## Decision

1. **One trigger, checked first.** The provisional path fires for exactly one exception —
   `anthropic_cost.VendorDataNotYetAvailableError` — caught **before** the generic `_EXPECTED_VENDOR_ERRORS`
   tuple in `llm_cost.py` (because it IS-A `VendorReportError`, a generic-first `except` would swallow it
   into the ordinary Blocked path). It is held as a one-element tuple so a future OpenAI analogue could be
   added without restructuring the call site — see Consequences for why that must be its own decision.

2. **Langfuse's own `totalCost` is the dollar figure, taken directly — no share multiply.** When the trigger
   fires AND Langfuse is reachable, each in-scope org's dollar figure for that vendor/day is Langfuse's own
   summed `totalCost` for that org's sessions that day. There is no real total, so there is no
   real-total × share formula and `proxy_share` is left NULL.

3. **Labeled so it can never masquerade as a reconciled real total.** The row carries
   `method='langfuse_estimate_provisional'` and `proxy_metric='langfuse_totalcost_estimate'` (never
   `admin_total_times_langfuse_share`). The web layer surfaces it with a distinct **"⧗ provisional estimate"**
   marker (`totals_render.py`/`org_render.py`/`costs_api.py`), keyed strictly on that `method` value and kept
   visually and textually distinct from OpenAI's existing best-effort **"≈"** per-model marker
   (`llm_model_render.py`) — the two caveats mean different things and are never conflated.

4. **Every genuine failure still Blocks — ADR-0032 §3/§4 stand unchanged.** Missing credential, real
   API/HTTP/network error, outage, rate limit, and reconciliation failure all keep raising the plain
   `VendorReportError` and keep Blocking with no estimate substitution. Widening the trigger to any broader
   exception would silently reintroduce the exact anti-pattern ADR-0032/0033 retired and is forbidden.

5. **R13 precedence is preserved.** If Langfuse itself is absent/unreachable, the fallback-eligible vendor is
   Blocked too — there is no proxy signal at all without Langfuse. R13/ADR-0007 take precedence over this
   fallback.

6. **Per-model breakdown is skipped, not fabricated.** No `llm_model_cost_line` rows are written for a
   provisional vendor/day; the per-model view renders an honest "no data" state rather than a false-confidence
   per-model split of a figure that is itself only an estimate.

7. **Self-correcting, not a standing state.** Once the day closes, the normal daily recompute re-runs the
   same (vendor, day) with the real Admin total, and the existing idempotent `cost_fact`/`unattributed_llm`
   upsert overwrites the provisional row in place (ADR-0003 recompute-in-place; no new mechanism).

## Consequences

- **ADR-0032 §1's categorical wording is now qualified, not reversed.** Langfuse's `totalCost` is used as a
  dollar figure in exactly one narrow, labeled, self-correcting, permanent-for-today case, and nowhere else.
  A future reader of ADR-0032/0033 should read this ADR alongside them; that is the whole point of recording
  it here rather than only in the BC8 ticket (the ticket tracks implementation; this ADR closes the
  cross-reference loop for anyone reading the retired-pattern ADRs).
- The provisional figure is distinguishable at both the data layer (`cost_fact.method`) and the UI layer
  (⧗ marker) from a reconciled real total — it cannot silently be treated as one.
- **Restatement is invisible to the user.** Recompute-in-place (ADR-0003) means "today's" provisional figure
  is overwritten by tomorrow's reconciled figure with no delta or audit trail; a user who read the day today
  and again tomorrow may see a different number for the same date. The ⧗ marker mitigates this by signaling
  "this will be restated," but no explicit before/after restatement is surfaced. Accepted here as an inherent
  consequence of ADR-0003 and of Langfuse's estimate being a *different* number from the vendor's billed
  total (that difference is the entire premise of ADR-0032) — flagged, not hidden.
- **Known residual gap (BC8 AC6, tasks.md Follow-ups):** `unattributed_llm` has no `method` column, so the
  provisional nature of its per-(day,vendor) row is recorded only in `job_run.stats` (`data_quality_note`),
  not queryable per-row. Closing this needs a forward-only migration (ADR-0008 discipline); out of scope
  here.
- **Precedent-slippage risk, stated plainly.** This reintroduces a pattern that was deliberately retired. The
  guardrail against creep is that the *sole* trigger is one specific exception type — not a category, not a
  broad "data not available" predicate — plus the distinct `method` label. Any future widening (an
  OpenAI-side analogue; applying this to any other "not yet available" condition; or lowering the bar from
  "structurally-permanent-for-today limitation" toward "temporarily unavailable") MUST be its own separately
  reasoned ADR referencing this one — it may not be an incremental loosening of this decision. Note also that
  this asymmetry is currently vendor-specific: only Anthropic raises `VendorDataNotYetAvailableError` today
  (a live probe found OpenAI did not need it), so if OpenAI ever begins HTTP-400ing the open day while still
  raising a plain `VendorReportError`, it would Block rather than estimate — an invisible cross-vendor
  inconsistency to watch, and the reason the trigger is a tuple rather than a single class.
- Does not reverse any prior ADR; the set remains append-only.
