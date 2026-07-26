# ADR 0002: finops role storage and email-only auth, given the `user_roles` width conflict

Status: deferred — sponsor decision 2026-07-18: all auth/access-control (R14, R15) dropped from
v1 scope entirely rather than resolved here (see spec.md "Deferred to next sprint"). This ADR's
question (path (a) prod DDL vs. path (b) app-owned grant table) is not decided, only postponed —
left `deferred` rather than `accepted`/`rejected` so the analysis below isn't lost when auth work
resumes in a later sprint.

## Context

Spec R14/R15 require access to be limited to two roles, `finops-admin` and `finops-read`, with a
role held under *any* org treated as global, authenticated by a lightweight email lookup against
Sonic's existing user record (no SSO). The spec's resolved open question states the global-role
interpretation was "confirmed by the table's owner; any org counts as global," implying the grant
lives in `sonic.user_roles`.

**Direct conflict with the source of truth.** `DATABASE_SCHEMA.md` shows `sonic.user_roles.role`
is `varchar(10)` (default `'admin'`, 92 existing rows). The mandated role names do not fit:
`finops-admin` is 12 characters and `finops-read` is 11. They **cannot** be stored in that column
as written. This is a spec-vs-schema contradiction, and the schema is the source of truth
(constitution rule 1). It cannot be silently worked around by truncating the names (which would
change the role identifiers the spec defines and QA tests against).

Available paths:
- **(a)** `ALTER TABLE sonic.user_roles ALTER COLUMN role TYPE varchar(N)` in Sonic production —
  a DDL change to a shared prod table. Per constitution rule 1 it must be reflected in
  `DATABASE_SCHEMA.md` first; per rule 5 it is a prod change needing per-run sponsor confirmation;
  and it writes to shared prod, which ADR-0001 and the spec's Non-Goals steer away from.
- **(b)** Store finops grants in the **app-owned** datastore (`finops_role_grant`, keyed by
  `sonic_user_id`/`email`), resolving identity by read-only email lookup against `sonic.user`.
  No Sonic-prod change. A grant here is inherently global to the dashboard, which is exactly the
  R14 behaviour. R15's "email lookup against Sonic's existing user record" is still honoured.
- **(c)** Reuse an existing short role code already present in `user_roles` — rejected: there is
  no existing value that means "finops," and overloading `admin` would grant cost access to every
  Sonic admin, violating R14's restriction.

## Decision

Adopt **(b):** finops-admin/finops-read grants live in the app-owned `finops_role_grant` table;
login is an email lookup against `sonic.user` (read-only); a grant is global across the dashboard;
sessions are short-TTL tokens in `login_session`. No write to Sonic production.

**This decision diverges from the spec's stated *assumption* that the grant lives in
`sonic.user_roles`.** It does not diverge from R14/R15's testable behaviour (global access for a
qualifying identity; email-only login; deny everyone else). Because it contradicts a
sponsor-resolved assumption, it is marked *proposed* and must be re-confirmed by the product-owner
and the `user_roles` table owner before C6 is built. If they instead require the grant to live in
`sonic.user_roles`, path (a) is mandatory and pulls in a prod DDL change, a `DATABASE_SCHEMA.md`
update, and sponsor confirmation — a materially larger, less reversible change.

## Consequences

- **If (b) is accepted:** zero Sonic-prod change; access control is self-contained and reversible;
  provisioning a finops user is an app-side insert plus their existing Sonic user record. Cost:
  finops membership is *not* visible inside Sonic's own role tooling, so it must be administered
  through this app.
- **If (a) is later mandated:** widening a shared 92-row table is low-risk mechanically but is
  still a production DDL + data change; it sets the precedent that this app can drive Sonic-prod
  schema changes, which ADR-0001 otherwise forecloses. It would need its own superseding ADR.
- Either way, RK5 (email-only auth resting on the trusted-network assumption) stands and is
  independent of where the grant is stored.
- Building C6 (auth) before this is signed off risks rework of the entire access layer.
