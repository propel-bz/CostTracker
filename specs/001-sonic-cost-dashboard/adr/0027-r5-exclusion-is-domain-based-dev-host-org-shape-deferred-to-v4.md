# ADR 0027: R5 exclusion matches by domain, not hardcoded org ID; exact in-scope org-count
verification is deferred to V4, same as ADR-0024's dev/prod precedent

Status: accepted — ratified 2026-07-19. Pure technical correction (domain-based matching is
strictly more robust than environment-specific hardcoded IDs, no real tradeoff) combined with an
application of ADR-0024's already-established dev/prod deferral pattern to a new instance of the
same underlying problem. Self-ratified, same category as ADR-0008/0011/0016/0017 — no product
decision to make, only which known-correct fix to apply. Supersedes nothing.

## Context

F3's developer, verifying `org_warehouse_map` against the real (dev-host) Sonic connection, found
`R5_EXCLUDED_ORG_IDS = {65, 780}` (hardcoded in `sonic_source_adapters.py`, consumed by
`app/compute/org_scope.py`) matches **zero rows** in the dev host's actual `sonic.organisation`
table. `trypropelai` exists there as `org_id=4`, not `65` — the numeric IDs 65/780 were confirmed
specifically against production (notes.md #11, cited throughout this project's specs), and simply
don't carry over to a different Postgres instance with independently-assigned serial IDs. This
means, on the dev host, R5's exclusion is currently a complete no-op: Propel's own internal/test
org is not excluded from any shared-pool ratio, exactly the distortion R5 exists to prevent.

Separately, the dev host's `sonic.organisation` table has 144 active rows, not the ~15 the spec's
"Grid" section assumes — 121 of them are clearly synthetic E2E-test fixtures (domains matching
`test-org-*`, `ctx-http-org-*`, literal `E2E Org`), evidently shared dev/test infrastructure noise
unrelated to this project. The spec's "13 in-scope orgs" framing (15 total minus 65/780) is a
production-data fact; it does not hold on this dev host and was never claimed to.

## Decision

1. **R5 exclusion matches by domain, not numeric org ID.** `R5_EXCLUDED_ORG_IDS` becomes
   `R5_EXCLUDED_DOMAINS = {"trypropelai", "propelbz"}` (or equivalent), resolved against
   `sonic.organisation.domain` at query time — correct regardless of what numeric ID either org
   happens to have in whichever environment the code runs against. This is a strict improvement,
   not a tradeoff: there is no scenario where hardcoding an environment-specific numeric ID is
   preferable to matching the stable, human-meaningful domain name. **Implemented by C1** (org
   resolution + R5 exclusion), not F3 — F3's own scope is `org_warehouse_map`, not `org_scope`.
2. **Exact in-scope org-count verification (spec's "13 orgs" / "15 total minus 2" framing) is
   deferred to V4**, the same way ADR-0024 deferred literal-production-instance connection
   verification. For v1 development against the dev host, the computation mechanism must correctly
   handle whatever set of orgs actually exists there (correctly excluding the two by domain,
   computing or blocking every other org present) — it does not need to see exactly 13 rows to be
   considered working. V4 AC2 (already the checkpoint for real-prod verification) is extended to
   also confirm the org count and R5 exclusion hold against real production data.
3. **Synthetic E2E-test orgs on the dev host are not specially filtered out.** They are ordinary
   in-scope orgs as far as v1's mechanism is concerned — computed or blocked like any other org.
   Filtering them would require a policy definition of "which orgs are real" that doesn't exist
   for this shared, non-project-owned dev host, and doing so silently would risk hiding the exact
   kind of dev/prod data-shape mismatch this ADR exists to surface honestly.

## Consequences

- C1 implements the domain-based exclusion; its own acceptance criteria should be read as
  requiring this, not the ID-based approach tasks.md's earlier draft assumed.
- Development-time runs against the dev host will process ~144 orgs, not ~13 — slower and noisier
  than the production shape, but not incorrect. Anyone reading dev-host output should expect a
  much larger grid than the spec's headline "13 orgs" framing until V4/production.
- V4's scope grows slightly: in addition to ADR-0024's literal-prod-connection check, it must
  confirm the domain-based exclusion correctly resolves to real production org IDs and that the
  production org count matches the spec's stated shape (or record a further ADR if it doesn't).
- This is the second instance of the same underlying class of finding (ADR-0024 was the first) —
  worth naming as a pattern: this project's dev-host substitute is a lower-fidelity stand-in for
  the connection mechanism, not for data shape, and both facts should be assumed to need separate
  verification at V4, not inferred from each other.
