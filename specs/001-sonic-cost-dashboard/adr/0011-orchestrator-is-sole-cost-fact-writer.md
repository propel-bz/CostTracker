# ADR 0011: Orchestrator + persistence layer is the sole `cost_fact` writer; pool-compute modules
return records, never persist directly

Status: accepted — ratified 2026-07-18. Pure technical-correctness decision with no product-facing
tradeoff, same category as ADR-0008: self-ratified rather than run through a full sponsor round.
References ADR-0004/0009 (`accepted`, which this ADR wires into the real run) and ADR-0003
(idempotent upsert discipline this ADR protects).

## Context

plan.md's "Read this first" flagged a live defect (RK-ORCH-UNWIRED): `app/compute/orchestrator.py`
registers `infra_storage`, `infra_shared`, and `data_pipeline` as `NotYetImplementedCategory`
placeholders that Block every in-scope org wholesale — even though `storage_shared_infra.py` and
`data_pipeline.py` already exist, are tested, and implement ADR-0004/0009's accepted "show-but-flag"
math. They are simply never called by the orchestrator. Left as-is, three of five cost categories
would ship permanently Blocked for every org, not because of missing credentials or data (the real,
honest reason `cost_gaps` exists to show) but because of an unwired code path — itself a form of the
dishonesty this project exists to eliminate, just at the deployment level instead of the data level.

A second, related defect (RK-DUP-UPSERT): `storage_shared_infra.py` and `data_pipeline.py` each
carry their own `INSERT ... ON CONFLICT` write directly into `cost_fact`, alongside the central
`persistence/cost_fact.py` upsert every other category path uses. Two independent write paths to
the same idempotency-constrained table is a latent divergence risk against ADR-0003's "re-run
updates in place, never duplicates" guarantee — a difference in upsert logic between the two paths
could silently violate R3 for exactly these two categories.

Neither defect has a genuine alternative resolution. The pool modules' math is already
sponsor-ratified (ADR-0004/0009); the only question is wiring, not whether to wire.

## Decision

1. **Wire `storage_shared_infra.py` and `data_pipeline.py` into `build_default_cells` /
   `run_orchestrator` as real producers**, replacing their `NotYetImplementedCategory` placeholders,
   threading the `pool_ruling` (show-but-flag) and per-period denominators exactly as ADR-0004/0009
   require — first re-verified against the live tree, since the code churns independently of this
   ADR and may have already been wired by the time a ticket picks this up.
2. **The orchestrator, writing through `persistence/cost_fact.py`, is the single authoritative
   writer of `cost_fact`.** Pool-compute modules (`storage_shared_infra.py`, `data_pipeline.py`,
   and any future category module) return records/data structures to the orchestrator; they never
   issue their own `INSERT`/`UPSERT` against `cost_fact` directly. Any existing direct-write code in
   those modules is removed as part of the wiring in (1), not left as a redundant second path.

## Consequences

- C3/C4/C6 build against a single, already-tested upsert implementation (`persistence/cost_fact.py`)
  for every category, closing RK-DUP-UPSERT's divergence risk structurally rather than by
  discipline alone.
- SC2's coverage check is strengthened to require that a category with its inputs actually present
  (manual total entered, credentials configured) yields real Computed cells, not merely that every
  cell is in one of the two allowed states — otherwise SC2 could pass while three of five categories
  are silently non-functional by construction, which is fabricated completeness, not honesty.
- Establishes a general pattern: any future cost-category module follows the same
  producer-returns/orchestrator-persists shape ADR-0011 sets here, the same way ADR-0008 established
  forward-only migration discipline.
- Does not change ADR-0004/0009's math or ADR-0003's period/upsert semantics — this ADR is about
  wiring and write-path discipline, not about re-opening either.
