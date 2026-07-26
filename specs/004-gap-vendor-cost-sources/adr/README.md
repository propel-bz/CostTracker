# ADRs for this spec

(#5, 2026-07-26 audit) This directory didn't exist before this note — this spec had **no**
`adr/` directory at all, even though it introduced several real ADRs. This repo's actual,
established convention is that every ADR, regardless of which spec introduced it, is numbered
sequentially and filed under
[`specs/001-sonic-cost-dashboard/adr/`](../../001-sonic-cost-dashboard/adr/) — dozens of
in-code docstrings already cite ADRs by that exact path, so moving files to match spec
ownership would break those references for no real benefit. This README exists so a maintainer
opening this directory finds a pointer instead of nothing.

This spec's own decisions:

- [ADR-0037](../../001-sonic-cost-dashboard/adr/0037-vendor-usage-cost-type-direct-usage-times-published-rate.md) — Parallel.ai and E2B are a new `vendor_usage` cost_type computed as direct usage × published rate (a third per-org dollar mechanism), not a reuse of `vendor_saas` or `llm`.
- [ADR-0038](../../001-sonic-cost-dashboard/adr/0038-customer-io-as-fourth-vendor-saas-proxy-slice-message-send-half.md) — Customer.io joins `vendor_saas` as a fourth manual-bill × proxy-share slice; message-send proxy = delivered-email-row count.
- [ADR-0039](../../001-sonic-cost-dashboard/adr/0039-vendor-usage-excluded-from-hubspot-spend-share-denominator.md) — `vendor_usage` (Parallel.ai + E2B) is excluded from the HubSpot spend-share denominator this round.

If you're adding a new ADR for work scoped to this spec, file it in
`specs/001-sonic-cost-dashboard/adr/` following the existing numbering, then add a link here.
