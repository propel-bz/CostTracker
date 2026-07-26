# ADR 0005: v1 ships unauthenticated on the trusted internal network

Status: accepted — sponsor scope decision 2026-07-18 (spec.md "Deferred to next sprint"),
compensating controls added by architect. Supersedes nothing; references ADR-0001 (read-only
boundary) and ADR-0002 (finops grant storage, left `deferred`).

## Context

The original spec required access to be limited to two finops roles authenticated by email
lookup (R14/R15) with an access-control success criterion (SC4). During planning, RK1 surfaced a
hard spec-vs-schema contradiction: the mandated role names `finops-admin` (12 chars) and
`finops-read` (11 chars) do not fit `sonic.user_roles.role`, which `DATABASE_SCHEMA.md`
(source of truth, line 2579) shows is `varchar(10)`. Rather than resolve grant storage
mid-sprint (a prod DDL change vs. an app-owned grant table — ADR-0002), the sponsor made a scope
decision on 2026-07-18: **drop authentication and access control from v1 entirely** and revisit
login/roles in a later sprint.

The direct consequence, stated plainly because it is easy to lose: in v1, **every dashboard page
and every JSON API endpoint (R18) — all of which show real per-tenant financial data — is
reachable with no login and no role check by anyone who can reach the service on the trusted
internal network.** The on-demand refresh trigger (R13) is likewise unauthenticated. The same
service holds a live **read-only credential to Sonic production** (196 GB, including `kms` and
`sonic.user`). So the entire confidentiality of tenant cost data, and a foothold to a prod
read-credential, now rest on a single unenforced environmental assumption: that the network is
trusted. This is a real, material security posture, not a formatting detail — and it is a
precedent for how this app treats the prod credential and the network-trust assumption, which is
why it is recorded as an ADR rather than left as a risk bullet.

## Decision

Ship v1 unauthenticated on the trusted internal network, as the sponsor decided — **with the
following compensating controls, which are mandatory, not optional, and are deployment
preconditions**:

1. **Bind to an internal-only interface / require VPN.** The service must never listen on a
   public interface. This is the single control the whole model rests on; it is enforced at
   deploy and re-checked whenever network topology changes.
2. **Prod credential stays strictly read-only with a bounded `statement_timeout`** (ADR-0001), so
   an unauthenticated caller cannot escalate to writes or exhaust Sonic production.
3. **Rate-limit and single-flight-guard `POST /api/refresh` (R13).** Because refresh is now
   unauthenticated, it is a denial-of-service and cost vector against Sonic prod and the external
   APIs. A concurrency guard (one run at a time) plus a coarse rate limit is required so that an
   unauthenticated caller cannot trigger unbounded parallel or rapid-fire recomputes.
4. **Do not deploy the deferred auth tables** (`login_session`, `finops_role_grant`; migrations
   `0007`/`0008`) in v1. Dead auth schema implies a control that is not present and misleads the
   next reader; the deferred design stays on disk but out of the applied v1 schema.
5. **Record "trusted network" as a tracked dependency**, not folklore — a visible precondition in
   deployment docs, owned and monitored.

## Consequences

- If this app is ever exposed beyond the trusted network — even briefly, even by
  misconfiguration — it is a full compromise of all tenant cost data and a foothold to a prod
  read-credential. The precondition is load-bearing; controls 1–3 are what keep the blast radius
  bounded until auth returns.
- **No SC4 (access-control) verification applies to v1.** The former access-control test matrix is
  descoped until auth is reinstated.
- This sets precedent for the app's treatment of the prod read-credential and the network-trust
  assumption. When a later sprint reinstates R14/R15, it must **supersede this ADR** and resolve
  the still-open grant-storage question (ADR-0002, `deferred`): app-owned `finops_role_grant` vs.
  widening `sonic.user_roles.role` in prod.
- Adding auth later is additive and technically reversible, but the posture shipped in the
  interim is externally visible; a data exposure in this window is not reversible reputationally.
  That asymmetry is the reason this is an ADR.
