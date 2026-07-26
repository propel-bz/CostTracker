# Sonic Cost Monitoring — Live Infrastructure Findings

> Working notes from a live, read-only walkthrough of the Propel Azure subscription (`Microsoft Azure Sponsorship`, ID `464c033f-0924-4084-89c2-7dcf8a2fbd4a`, tenant `propel.bz`) and the self-hosted Langfuse instance, done to ground `final_solution.md` (written assuming AWS/Spark/Kubernetes) against what's actually running. Session date: 2026-07-17. This file is appended to as exploration continues — treat later sections as newer.

---

## 1. Top-level facts that change the original plan

- **Cloud is Azure, single subscription, 30 resource groups, 238 resources.** The original screenshot the user provided was only the `sonicdashboard-prod` resource group — accurate for that RG, but a small fraction of the real footprint.
- **Cost Management shows zero data** for July and June 2026, despite the investigating account holding both `Cost Management Reader` and `Reader` roles (verified via Access Control → View my access). Not a permissions problem — needs investigation with whoever owns billing on this subscription before any $ figures can be validated.
- **Azure OpenAI is in use** (a pre-built "Azure OpenAI" smart view exists in Cost Management, filtered to `ServiceName: Cognitive Services` / `MeterSubCategory: Azure OpenAI`) — LLM inference is not 100% external-to-Azure as first assumed.
- **A self-hosted Langfuse deployment exists** (`propel-langfuseprod`) and already computes real per-model, per-trace dollar cost for both Anthropic and OpenAI usage — but traces are **not** tagged with `org_id`/`workspace_id`. See §5.
- **Real Spark (Azure Databricks) and real Kubernetes (AKS, via Airbyte and n8n) are both genuinely in production use.** The original AWS-flavored doc's Spark/K8s-oriented mechanisms are more applicable than initially assumed when reconciling against the DB schema alone — just need Azure-native versions of the same mechanisms (Databricks instead of raw Spark-on-EMR, AKS instead of EKS).
- **Multiple independent Postgres + Redis pairs exist**, each scoped to one product surface (Langfuse has its own DB+Redis, the data platform/Databricks has its own Redis, `propel-analytics`/Superset has its own DB+Redis, `wellrank-app` has its own Redis) — separate from `proddashboarddatabase` (the DB the original `DATABASE_SCHEMA.md` documents). **4 separate Redis instances confirmed now.** Infra cost is not concentrated in one shared DB the way the brief's phrasing ("shared backend, database, cache") implies.
- **Other products share this subscription, and `wellrank-app` confirmed shares `proddashboarddatabase` specifically**: it has its own full compute stack (Container Apps, its own Redis, own Container Registry) but **no dedicated Postgres of its own** — it reads/writes the `wellrank` schema inside the same `proddashboarddatabase` instance Sonic uses. This confirms the DB-storage-bytes allocation key must explicitly exclude wellrank's (and any other non-Sonic tenant's) share before splitting the remainder across Sonic orgs — this is now a confirmed fact, not a hypothetical risk. `irona` (three Langfuse projects: `irona-dev`, `irona-stage`, `irona-prod`) remains unmatched to any Azure resource group.
- **Two more exclusions found live in `sonic.organisation` itself (2026-07-18)**: org 65 (`trypropelai`) and org 780 (`propelbz`) have domains matching Propel's own (`trypropel.ai`, `propel.bz`) — these read as Propel's own internal/test organizations sitting in the same 15-row org table as real clients, not customers. Allocating shared cost to them alongside real clients would distort every ratio in this document. Needs an explicit exclusion list (same treatment as `wellrank`) before any real allocation run — flagged, not yet confirmed with anyone who'd actually know.
- **A second, Container-Apps-based agent system exists** (`propel-agent-system`: `meta-agent-backend`, `meta-ui`, `tool-warehouse`), separate from the Function-App-based `sonic` resource group. May correspond to the `sonic-new-2k26` Langfuse project (a newer build running alongside the current production system) — not yet confirmed which is authoritative for cost purposes, or whether both are simultaneously live.

---

## 2. Azure resource-group inventory

### 2.1 Fully explored

| Resource group | Contents | Cost-relevance |
|---|---|---|
| `sonicdashboard-prod` | VM (`sonic-dashboard`), Function App `sonicdashboard-prod-sonic-func` on **Y1 (Consumption) plan, Linux, scale-to-zero**, `proddashboarddatabase` (Azure Postgres Flexible Server — the DB `DATABASE_SCHEMA.md` documents), 2 Storage accounts, Log Analytics, VNet/NSG. 14 resources total, matches the original screenshot exactly. | Matches brief's original framing. Function App is metered per-execution (count × duration × memory) — one of the most directly attributable compute costs available if invocations carry `org_id`. |
| `sonic` | 42 resources. Several **independent** Function Apps/App Services, each its own billable unit: `analyticsgoogleworkspace` (Google Workspace analytics connector, Linux Function App), `propel-website-agent`, `propelwebsiteagent`, `propelwebsitescrapper`, `query-runner-reports-prod` (4 separate `ASP-sonic-*` App Service plans). | Broader Sonic backend/agent compute. Cost surface spread across many small services, not one monolith — each needs its own org-tagging story. |
| `airbyte` | Two **actively monitored** AKS clusters (`airbyte-cluster`, `airbyte-cluster-2` — looks like a migration in progress), with CPU/Memory metric alert rules, Prometheus rule groups, Azure Monitor workspace, Data Collection Rules. | Very likely the real Braze/Mixpanel/Customer.io ETL engine feeding the per-org client-warehouse Postgres schemas (`tryedencom`, `hookmusiccom`, etc.) — not the `sonicdashboard-prod` Function App as first guessed. **Not yet confirmed**: whether Airbyte connections map 1:1 to a single client/org (would make this `direct` attribution) or share compute across clients on the same cluster (would need `allocated`). |
| `databricks` | Genuine **Azure Databricks Service** (`propel-databricks`), its own `Azure Cache for Redis` (`managed-redis-data-platform`), 3 environment-scoped storage accounts (`propeldatadev`, `propeldataprod`, `propeldatastage` — looks like an ADLS-style data lake), 2 NSGs, 2 VNets, Log Analytics. 20 successful deployments, 2 failed (iteration, not abandonment). A sibling RG `databricks-rg-poc-databricks-...` exists too (likely an earlier trial, not yet checked in detail) and `databricks-app` (not yet checked). | Real, active Spark workload. Makes `final_solution.md`'s original Spark-cluster mechanism (SparkListener, job groups, executor CPU-seconds) directly relevant — needs re-targeting at Databricks' Azure-native job/cluster APIs instead of a generic AWS-EMR-style Spark deployment. **Not yet confirmed**: per-org job/cluster tagging. |
| `propel-langfuseprod` | Self-hosted Langfuse: `propel-langfuseprod-lf-web` + `propel-langfuseprod-lf-worker` (Container Apps) on `langfuseprod-public` (Container Apps Environment), dedicated Postgres (`propel-langfuseprod-langfuse-pg`), dedicated `Azure Managed Redis` (`langfuse-redis-managed`), 3 Storage accounts, a `sync-resource` Function App (purpose not yet checked), Log Analytics. Public URL is `https://prompt.propel.build`. | See §5 — this is the richest source of LLM cost data found so far, but needs a join to Sonic's own tenant identity, not a ready-made per-org breakdown. |
| `propel-analytics` | Own Postgres (`analytics-database`), a Function App (`propel-analytics-app`) + its own Application Insights, a **staged Apache Superset** deployment (`superset-stage` Container App + `superset-stage-redis-propel` Redis + `supersetstage` Container Registry), Storage account, Log Analytics. | Internal BI/reporting stack, "stage"-suffixed — likely internal analytics tooling rather than customer-facing. Another dedicated Postgres+Redis pair to account for when scoping what's Sonic-attributable. |
| `queryrunnerreportsprod` | One resource: `FLEX-query-runner-reports-prod-d61c`, a **Flex Consumption** Function App plan. | Minimal footprint. Likely backs `sonic.reports`/`sonic.queries`/`sonic.org_report_results`. |
| `propel-kms` | **Empty — zero resources, no deployments.** | The `kms` schema (`kms.api_keys`, `kms.secrets`, `kms.users`) lives inside `proddashboarddatabase` itself; this RG is an unused/reserved placeholder despite the name. No cost relevance. |
| `n8n` | Single AKS cluster (`n8n-cluster`) with CPU/Memory metric alerts, Data Collection Rule, action group. 5 resources, 6 successful deployments. | Smaller footprint than Airbyte's two clusters — likely a secondary workflow-automation tool (n8n is a Zapier-style automation platform), not the primary Braze/Mixpanel/Customer.io ETL engine. Role in the data pipeline not yet confirmed. |
| `clickhouse-prod` | Single self-managed VM running ClickHouse (not an Azure-managed service) + IP/NIC/Disk/VNet/NSG. 6 resources, no monitoring/alerts configured. | Purpose unconfirmed — could be an OLAP backend for reporting/analytics, or belong to another product entirely. Low activity signal (no alerting set up) relative to Airbyte/Databricks. |
| `propel-agent-system` | 3 Container Apps (`meta-agent-backend`, `meta-ui`, `tool-warehouse`) on a dedicated Container Apps Environment, own Container Registry, Log Analytics. 2 failed / 2 succeeded deployments — active iteration. | `tool-warehouse` likely relates to `sonic.tool`/`sonic.tool_learnings`/`sonic.tool_result_archive`. Possibly the infrastructure behind the `sonic-new-2k26` Langfuse project — i.e., a newer, Container-Apps-based rebuild of the agent backend running alongside (or replacing) the Function-App-based `sonic` RG. |
| `propel-context-engine` | **Not RAG/embeddings infra as the name suggested.** Contains `android-app-crawler` (VM) and `test-multi-emulators` (VM) — Android app crawling/emulation infrastructure. 19 resources across 2 pages (only page 1 fully reviewed), 3 failed / 6 succeeded deployments. | Matches the `sonic.screens` table (`screen_id`, `actions`, `app_package_name`, `incomings`/`outgoings`) found in `DATABASE_SCHEMA.md` — this builds UI/screen context by crawling a client's mobile app, not a RAG pipeline. Cost-relevance to the 4 brief categories unclear — possibly a fifth, uncategorized cost type, or falls under "data pipeline" broadly. |
| `wellrank-app` | `wellrank-env` (Container Apps Environment), `wellrank-redis` (Azure Cache for Redis — the 4th Redis instance found), `wellrank-web` + `wellrank-worker` (Container Apps), `wellrankacr` (Container Registry), Log Analytics. **No dedicated Postgres.** | Confirms wellrank is a separate product with its own full compute stack, sharing only `proddashboarddatabase` (via the `wellrank` schema) with Sonic. Definitively out of scope for Sonic per-org cost, but its share of `proddashboarddatabase` must be excluded from the shared-infra allocation base. |

### 2.2 Not yet explored

- `propel-root`, `propel-sonicmcpdev`, `propel-stage` — likely dev/staging variants; lower priority than the prod-labeled RGs above per current focus.
- `sonicdashboard-dev`, `sonicdashboard-stage` — dev/stage twins of the explored prod RG.
- `databricks-app`, `databricks-rg-poc-databricks-cpzxkkoy3ugtk` — siblings of the explored `databricks` RG.
- Housekeeping/auto-generated, likely low-value to inspect further: `DefaultResourceGroup-CCAN/CID/CUS/EA` (Azure auto-created defaults), `NetworkWatcherRG` (confirms NSG Flow Logs infra is available if needed), `MA_defaultazuremonitorworkspace-cin_centralindia_managed` (managed Azure Monitor workspace), `claude-web-apps` (unclear ownership/purpose), `MC_airbyte_*` / `MC_n8n_*` (auto-generated AKS node resource groups — already represented via their parent clusters above).

---

## 3. Langfuse deep-dive

- URL: `https://prompt.propel.build` (self-hosted, Container Apps). Requires its own login (email/password or Google SSO) — **separate from Azure AD**, gated by per-org invite inside Langfuse itself (the investigating account initially had zero orgs and had to be invited).
- **Org: `propel`**, with 5 projects: `sonic`, `sonic-new-2k26`, `irona-dev`, `irona-stage`, `irona-prod`.
- The `sonic` project, last 24h snapshot: **144 traces, $140.11 total model cost**, across `claude-opus-4-8` ($133.57 / 24.82M tokens), `claude-sonnet-4-6` ($6.00 / 1.75M tokens), `claude-opus-4-7` ($0.37), `gpt-5-mini-2025-08-07` ($0.16), `gpt-5.5-2026-04-23` ($0.0015) — confirms mixed Anthropic + OpenAI usage as the user stated earlier.
- **Raw trace shape** (pulled directly from the `traces.byId` tRPC API response, two independent traces checked, identical shape):
  ```json
  {
    "name": "propel",
    "environment": "prod",
    "tags": ["sonic"],
    "userId": "585",
    "sessionId": "20c9731f-34a6-4af0-a8e1-c51398c3756f",
    "metadata": "{\"chatId\":\"846f2449-...\",\"messageId\":21282}"
  }
  ```
  - **No `org_id` or `workspace_id` field anywhere.** This rules out "just query Langfuse" as a shortcut for per-org LLM cost.
  - `userId` is a small integer — matches `sonic.user.id` shape.
  - `sessionId` is a UUID — matches `sonic.chat_sessions.id` shape exactly.
  - `metadata.chatId` — matches `sonic.chats.id` shape; `metadata.messageId` — matches `sonic.messages.id` (integer PK).
  - **Join path to org**: `langfuse trace.sessionId → sonic.chat_sessions.id → sonic.chat_sessions.org_id`. Since `chat_sessions` already carries `org_id`/`workspace_id` directly, this is a one-hop join, not a rebuild. Alternative/cross-check path via `metadata.chatId → sonic.chats.id → sonic.chats.workspace_id`.
- Also present: a `sync-resource` Function App inside `propel-langfuseprod` (not yet inspected — name suggests it syncs Langfuse data somewhere, possibly relevant to how cost data could be exported without hitting the live API repeatedly).
- **Open item**: `sonic-new-2k26` project not yet checked (could be a newer/parallel version of the same app — worth confirming which one is actually the live production write path, or if both are, simultaneously). `irona-*` projects not yet checked at all — need to establish what "irona" is and whether it's Sonic-adjacent or a fully separate product.

### 3.1 API vs. direct DB access — resolved (2026-07-17)

`propel-langfuseprod` has its own dedicated Azure Postgres instance (`propel-langfuseprod-langfuse-pg`, confirmed in §2.1), which raised the obvious question of whether the AI/LLM cost-by-session query (§9's first formula) should just run raw SQL against it instead of hitting Langfuse's API repeatedly. Dedicated research (32 sub-agents, adversarially verified) settled this decisively: **no — use the public API, not direct DB access, and the raw-SQL approach originally sketched in the PoC script was factually wrong, not just unverified.**

- **Wrong datastore.** For a self-hosted Langfuse v3 instance (the current architecture, live since December 2024 — predates and is unrelated to the January 2026 ClickHouse acquisition), trace/observation/cost data lives in **ClickHouse**, not Postgres. That dedicated Postgres instance holds only transactional/config data — users, projects, API keys, prompts, settings. Confirmed against Langfuse's own self-hosting infrastructure docs and its ClickHouse migration files on GitHub.
- **Wrong column, even hypothetically.** The PoC script's draft query assumed a Postgres column `calculated_total_cost`. That column name is real, but only as a legacy pre-v3 Postgres field — the live ClickHouse column (where cost data actually is today) is named `total_cost`.
- **Direct schema access is explicitly unsupported, by Langfuse's own documentation** — not just fragile in practice. Langfuse's self-hosting docs state the ClickHouse schema "is not a stable API contract" and can change across releases without notice, and name the Public API as the intended compatibility surface. So the fix isn't "point the same query at ClickHouse instead" — it's "don't query the internal schema directly at all."

**The replacement: Langfuse's public Metrics API, v1 specifically.**
- `GET {LANGFUSE_HOST}/api/public/metrics`, HTTP Basic Auth (`public_key`:`secret_key` from Project Settings → API Keys).
- Query: `{"view": "traces", "dimensions": [{"field": "sessionId"}], "metrics": [{"measure": "totalCost", "aggregation": "sum"}], "filters": [], "fromTimestamp": ..., "toTimestamp": ..., "config": {"row_limit": 1000}}` — returns `sessionId` + summed cost **pre-aggregated server-side**, in one call for a typical month. No rate limits apply on self-hosted deployments.
- **Must use v1, not v2**: v2 explicitly forbids grouping by `sessionId` (a declared high-cardinality dimension, filter-only, HTTP 400 if attempted) and depends on a Cloud-only data model not yet available for self-hosted instances — Langfuse's own SDK migration guide tells self-hosted users to keep using the `_v1`/legacy methods for exactly this reason.
- **No cursor exists on this endpoint** — `row_limit` caps at 1000 and must always be set explicitly (v1 emits no `LIMIT` at all if omitted, an unbounded-result footgun). A month with more than 1000 distinct sessions needs re-querying in smaller (e.g. weekly) time windows, merged client-side by `sessionId`.
- Implemented and unit-tested in `poc_org_cost_allocation.py`'s `LangfuseSource` class — both the single-call path and the automatic weekly-rechunk-on-truncation path.

This replaces the raw-SQL `LangfuseSource` implementation described in an earlier version of this file/script (and referenced in §4.1/§5's diagram as "Langfuse... own Postgres") — the join to `org_id` via `sonic.chat_sessions` is unaffected and still correct, only the mechanism for getting Langfuse's own cost number changed.

---

## 4. Cost category mapping — measured vs. join-required vs. must-estimate

Per the brief's four categories. "Measured directly" = a real number already exists somewhere and just needs reading. "Join required" = real numbers exist in two places and need a mapping step, not statistical estimation. "Must estimate/allocate" = no per-org signal exists at all today; requires a proxy.

### 4.1 AI / LLM usage

| Sub-item | Status | Detail |
|---|---|---|
| Dollar cost per model call (Anthropic + OpenAI) | **Measured directly** | Langfuse already computes this correctly per trace/generation, priced per real provider rates. |
| Attribution to org | **Join required** | `sessionId`/`chatId` → `sonic.chat_sessions`/`sonic.chats` → `org_id`. Needs a scheduled job pulling cost from Langfuse's **public API** (confirmed the right mechanism, not direct DB access — see §3.1) and joining against Sonic's Postgres — not a new tagging gateway. |
| Azure OpenAI usage specifically | **Must confirm scope** | A Cost Management smart view for Azure OpenAI exists, meaning some inference may be billed directly via Azure rather than (or in addition to) whatever Langfuse observes. Need to determine whether Azure OpenAI calls are also proxied through Langfuse (in which case Langfuse's number is complete) or bypass it (in which case there's a second, currently invisible cost stream). |
| Embeddings (`sonic.embedding`, `sonic.file_chunks`, `sonic.tool_learnings`, `sonic.tool_result_archive`) | **Must estimate / gap** | No evidence yet that embedding calls are traced in Langfuse at all (the two traces checked were both chat/tool-call generations). Needs a specific check for `type: EMBEDDING` observations in Langfuse, or a fallback estimate from chunk text length. |
| OpenAI code-interpreter/container costs (`sonic.message_artifacts.openai_container_id`) | **Join required — same mechanism as chat inference** | **Decision (2026-07-17): track via Langfuse, not a separate OpenAI-Projects-per-org connector.** Folded under this category rather than treated as a third-party vendor, since it's the same provider/mechanism as everything else here. Open verification item: confirm Langfuse actually captures container/code-interpreter tool calls as priced observations (not yet checked — the two traces inspected so far were plain chat generations, not tool/container calls). If it does, the existing `sessionId → chat_sessions.org_id` join covers this too, with no new infrastructure. |

### 4.2 Infrastructure & compute

| Sub-item | Status | Detail |
|---|---|---|
| Client-warehouse Postgres storage (`tryedencom`, `hookmusiccom`, etc. schemas in `proddashboarddatabase`) | **Measured directly** | Exact via `pg_total_relation_size` per schema — no sampling needed. This is the basis for the user's chosen allocation key (DB storage bytes owned). |
| `proddashboarddatabase` compute/IOPS | **Must estimate** | No per-org query tagging observed yet; would need the query-comment (`sqlcommenter`-style) approach from `final_solution.md`, ported to Azure Postgres Flexible Server (same underlying engine, so the mechanism itself should still work — not yet verified live). |
| VM (`sonicdashboard-prod-sonic-dashboard`) CPU/RAM | **Must estimate** | No per-org signal on a bare VM; needs a proxy (the user has already chosen storage-bytes as the allocation key generally). |
| `sonicdashboard-prod-sonic-func` compute | **Could be measured, not yet wired** | Consumption plan bills per-execution; if `org_id` were added to invocation logging (Application Insights custom dimension), this becomes `direct`. Not currently tagged as far as confirmed. |
| Redis instances (4 found: `langfuse-redis-managed`, `managed-redis-data-platform`, `superset-stage-redis-propel`, `wellrank-redis`) | **Out of scope for Sonic-org allocation** | None of these look like a general-purpose, Sonic-app-level tenant cache the way `final_solution.md`'s Cache section assumed (SCAN-sampling, per-namespace ops). Each is scoped to a specific product/internal tool (Langfuse, the Databricks data platform, Superset, wellrank). No shared, Sonic-tenant-facing cache found anywhere in the subscription so far. The Cache section of the original design likely does not need porting at all. |
| Multiple dedicated Postgres instances (Langfuse's own, `propel-analytics`'s own) | **Likely internal-tooling overhead, not Sonic-customer cost** | Consistent with `final_solution.md`'s own Assumption A12 (the cost-attribution/observability system's own infra is platform overhead, not customer-attributable) — though these predate this project and serve broader purposes (LLM observability, BI), so this needs an explicit decision, not just an analogy. |

### 4.3 Data pipeline

| Sub-item | Status | Detail |
|---|---|---|
| Ingestion volume per org | **Measured directly for 5 of 15 orgs — confirmed live, corrected from earlier assumption** | First live run against `poc_org_cost_allocation.py` (2026-07-18) confirmed `reporting_ingestion_runs` only exists in **`tryedencom`, `mightyquinnsbbqcom`, `kiaoracom`, `hellomaviecom`, `helimedscom`** — 5 of 15 orgs. The other 10 (`tradesmartonlinein`, `hookmusiccom`, `naturalcyclescom`, `xbnkapp`, `fsale`, `weglowapp`, `struthealthcom`, `trypropelai`, `swipehealthai`, `propelbz`) don't have this table at all. Earlier framing ("real signal, duplicated across schemas") overstated its coverage — it was only directly confirmed for `tryedencom` at the time. **This is a real gap, not just decentralization**: as currently implemented, an org without the table silently computes a $0.00 pipeline share, which *under*-allocates its true cost and shifts more onto the 5 orgs that happen to have it. Needs either a universal replacement signal or an explicit "these 10 orgs use a different data-pipeline connector/pattern, not captured by this proxy" carve-out before this category can be trusted platform-wide. |
| Ingestion compute cost per org | **Must estimate — pending Airbyte/Databricks internals** | Neither Airbyte's AKS cluster cost nor Databricks' job cost has a confirmed per-org tagging mechanism yet. Airbyte natively has a "connection" concept (source+destination pair) that may already be scoped per client — needs checking inside Airbyte's own UI/API, not just the Azure resource shell. |
| Legacy `pg_cron` (`cron.job`/`cron.job_run_details`) | **Confirmed unused** | 0 rows in both tables — whatever schedules ingestion, it isn't pg_cron. |

### 4.4 Third-party / per-seat

| Sub-item | Status | Detail |
|---|---|---|
| Fathom, Notion, HubSpot (user-confirmed in scope; OpenAI containers moved to §4.1 — same provider/mechanism as chat inference, tracked via Langfuse) | **Flat cost — see §6 for the content-volume allocation method now being added** | Only identifiers exist in the DB (`fathom_webhook_logs`, `client_notion`, `invoice.hubspot_deal_id`). All three vendors bill flat-per-seat with no usage-cost API (confirmed via research, §6) — so per-org attribution has to come from a proxy we compute ourselves, not from the vendor. |

---

## 5. Service-to-service cost-flow map (current understanding, will firm up as exploration continues)

```mermaid
flowchart TB
    subgraph Client-facing["Sonic — client-facing"]
        VM[sonicdashboard-prod VM<br/>dashboard UI]
        Func1[sonicdashboard-prod-sonic-func<br/>Y1 Consumption]
        SonicApps[sonic RG — multiple Function Apps<br/>website-agent, scraper, GWorkspace connector, query-runner]
        DB[(proddashboarddatabase<br/>Postgres Flexible Server<br/>sonic schema + per-org warehouse schemas)]
    end

    subgraph LLM["LLM inference"]
        Providers[Anthropic + OpenAI + Azure OpenAI]
        Langfuse[Langfuse<br/>propel-langfuseprod<br/>cost via public API, not its own Postgres -- see 3.1]
    end

    subgraph Pipeline["Data pipeline"]
        Airbyte[Airbyte on AKS<br/>2 clusters]
        Databricks[Azure Databricks<br/>own Redis + 3 storage accts]
        Sources[Braze / Mixpanel / Customer.io]
    end

    subgraph Internal["Internal tooling — likely platform overhead, not customer cost"]
        Superset[Superset BI<br/>propel-analytics<br/>own Postgres + own Redis]
        QueryRunner[query-runner-reports-prod<br/>Flex Consumption]
        AgentSys[propel-agent-system<br/>meta-agent-backend / meta-ui / tool-warehouse<br/>possibly = sonic-new-2k26]
        ContextEngine[propel-context-engine<br/>android-app-crawler + emulators]
    end

    subgraph OtherProducts["Other products — share proddashboarddatabase but NOT Sonic-attributable"]
        Wellrank[wellrank-app<br/>own Container Apps + own Redis<br/>NO own Postgres]
        Irona["irona-dev/stage/prod<br/>(Langfuse projects only —<br/>Azure footprint not yet found)"]
    end

    SonicApps -- LLM calls, traced --> Langfuse
    AgentSys -- LLM calls, traced? --> Langfuse
    Langfuse -- proxies to --> Providers
    VM -- reads/writes --> DB
    SonicApps -- reads/writes --> DB
    Sources -- ingested by --> Airbyte
    Airbyte -- lands raw data --> DB
    Databricks -- transforms --> DB
    QueryRunner -- reads --> DB
    Superset -- reads for internal BI --> DB
    ContextEngine -. "writes to sonic.screens?" .-> DB
    Wellrank -- "wellrank schema only" --> DB

    Langfuse -. "join: sessionId -> chat_sessions.org_id" .-> DB
```

**Key uncertainty this diagram flags**: whether Airbyte/Databricks compute is genuinely shared across all client orgs on common clusters (→ needs an allocation key) or effectively isolated per client via separate connections/jobs (→ could be `direct`). This is the single highest-leverage thing left to confirm for the Data Pipeline category. Second uncertainty: whether `propel-agent-system` is a live parallel production path (doubling the compute surface to attribute) or a not-yet-launched rebuild (out of scope for now).

---

## 6. Third-party vendor cost API research (2026-07-17)

Ran independent research + adversarial verification (parallel agents, one per vendor, every claim fact-checked against live vendor docs) on Fathom, Notion, and HubSpot. (OpenAI containers was researched in this same pass but has since been reclassified under §4.1 — AI/LLM, tracked via Langfuse — per a later decision; its findings are preserved there, not here.) **Bottom line: none of these three vendors expose a usage-cost API. All three bill flat-per-seat, and no amount of engineering effort unlocks a native per-org signal, because the underlying billing itself isn't usage-metered per client for any of them.**

| Vendor | Pricing model | Usage/cost API | Granularity | Verdict |
|---|---|---|---|---|
| **Fathom** | Flat per-seat: Free / Premium $16–20/mo / Team $15–19/user/mo / Business $25–34/user/mo / Enterprise custom. **No plan has any per-minute or per-meeting charge.** | Partial — a real API exists (List Meetings, List Teams, webhooks, **and a per-meeting transcript endpoint** — see §6.1) but exposes no duration/minutes field, no usage rollup, and **no billing/invoice API at all** | None that maps to a dollar figure natively — there is no usage-based cost component for Fathom itself to attribute | **No native split — see §6.1 for the content-volume proxy method now being added instead.** |
| **Notion** | Flat per-seat/member: Free / Plus $10/member/mo / Business $20/member/mo / Enterprise custom, plus narrow non-core add-ons (AI credits, custom domains) that are additive, not a replacement for seat billing | **No.** No usage or cost API of any kind — not even API-call volume | None — the only queryable thing is a seat/member list (`GET /v1/users`, or SCIM on Enterprise) | **No native split — see §6.1 for the content-volume proxy method now being added instead.** |
| **HubSpot** | Hybrid: Sales/Service Hub flat per-seat; Marketing Hub scales by a portal-wide "marketing contacts" tier that auto-upgrades on overage | Partial — the only usage endpoint reports API-call volume vs. daily cap, **not** dollars, seats, or contact-tier consumption | None natively — HubSpot bills one subscription per portal, with no sub-account/per-client-org split anywhere | **Flat shared cost — and a correction to an earlier assumption.** `sonic.invoice.hubspot_deal_id` is **revenue-side CRM data** (a sales deal tied to a client contract), **not a cost-attribution key** — confirms the doubt already flagged in §4.4. Don't conflate deal tracking with vendor cost. No content-volume proxy applies here (no per-client content object to measure) — bucket as shared-platform-fees. |

### 6.1 Content-volume allocation methods (added 2026-07-17, per user decision; specs completed via verified research)

Directive from the user, to be extended over time ("we will add more ways"). Both methods below are `measured-proportional`-style allocation in `final_solution.md`'s taxonomy — an exact, locally-computed usage quantity (word count) splitting a real, known aggregate (the flat vendor invoice) — even though the vendor itself supplies no usage-based billing. The estimation risk sits entirely in whether word count is a *fair proxy for value*, not in the measurement itself (counts are exact, not sampled). Full research trace: 73 sub-agents, every API claim adversarially verified against live Fathom/Notion documentation — several early-draft claims were caught and corrected in the process (noted inline below).

**1. Fathom → word count**
- Auth: `X-Api-Key` header against `https://api.fathom.ai/external/v1/*`.
- Resolve org first: `fathom_webhook_logs.meeting_id → client_meetings.org_id` — short-circuit before spending a rate-limited call on an unmatched meeting.
- Retrieval: `GET /recordings/{recording_id}/transcript` per meeting (targeted/incremental path — matches the webhook-driven flow already in place). A bulk path also exists (`GET /meetings?include_transcript=true`, cursor-paginated) but isn't available for OAuth-connected apps.
- **Data shape is never a plain string** — always an array: `[{speaker: {display_name, matched_calendar_invitee_email}, text, timestamp}, ...]`. Word count must sum `text.trim().split(/\s+/).length` across every segment, not split one concatenated string.
- Rate limits: both retrieval paths count against Fathom's "heavy request" tier (30 calls/60s, degradable to 5/60s). At ~500 transcripts/month this is a non-issue (worst case ~100 min for a full burst backfill). *Correction caught in verification: there is no configurable page size on the bulk path — only `cursor` — so heavy-call count can't be reduced by batching.*
- Speaker separation (to exclude our own team's words, counting only the client side) is possible but best-effort only: join `matched_calendar_invitee_email` against the meeting's `calendar_invitees[].is_external` — both fields are explicitly nullable, so unmatched speakers need a fallback heuristic (e.g. team email-domain check). No documented guarantee of 100% attribution.
- No documented length limit on a single transcript — add a defensive sanity-check threshold rather than assuming arbitrarily long meetings are safe.

**2. Notion → word count**
- Auth: bearer token + `Notion-Version: 2025-09-03` header.
- Resolve org first via `client_notion` (workspace/database → `org_id`), same short-circuit principle as Fathom.
- Step 0: `GET /v1/databases/{database_id}` → `data_sources[]` (resolve once per database, cache it — this is the post-2025-09-03 API split noted in §2 earlier in this file).
- Step 1: `POST /v1/data_sources/{data_source_id}/query`, paginate via `start_cursor`/`has_more`. Page `properties` (title, rich_text/select/people custom columns) carry text too — capture at this step, separate from block content.
- Step 2: recursive block-children crawl per page, root call `GET /v1/blocks/{page_id}/children`, recursing into any block with `has_children: true`. `child_page` blocks are leaf references (sub-page content isn't inlined — need a fresh recursion root, and a decision on whether nested sub-pages count toward the parent client's total). `synced_block` instances need resolving back to their source.
- Text lives in `rich_text[].plain_text` for most block types; `table_row` uses `cells` (array of arrays) instead; `equation` blocks use a separate `expression` field; media blocks (image/video/code/pdf/bookmark/audio) can carry an optional `caption` rich_text array.
- Rate limits: ~3 req/s per connection (plus an unpublished workspace-wide cap). Self-computed estimate for 50 databases × 200 pages: ~30,000 requests ≈ **2.5–3.5 hours** of serialized crawling — budget accordingly, this is not a cheap live query, it's a batch job.
- **Incremental crawling is worth building**: both pages and blocks carry `last_edited_time`, and the data-source query filter supports `on_or_after` on that field — fetch only what changed since the last run. Caveat: undocumented (and reportedly inconsistent — a GitHub-reported case where `blocks.children.append` doesn't bump the ancestor page's timestamp) whether editing a nested block always bumps the ancestor page's `last_edited_time`. **Recommendation: use the incremental filter as the fast path, paired with a periodic full-reconciliation crawl as a correctness safety net.**
- No API-level bulk export exists — the only bulk mechanism is a manual UI-triggered whole-workspace export (up to ~30 hours, not filterable to one client database). Not a substitute for the recurring per-client crawl above.

**Is word-count a recognized allocation pattern?** FinOps Foundation formally recognizes proxy-metric-based allocation as a category (their "Managing Shared Cloud Costs" guide names three models: even split, fixed proportional, variable proportional — with example proxies like support-ticket count, data-transfer GB, vCPU-hours). **Word count specifically is not a named pattern anywhere.** The closest real analogy is FinOps's own "Token Economics" working-group guidance, which treats LLM tokens (which correlate with word/character volume) as one of the only portable mechanisms for internally allocating AI vendor cost when the vendor doesn't expose per-team billing — plus the translation industry's decades-old cost-per-word convention (though that's the vendor's own outward billing unit, not an internally-computed reallocation proxy). Every meeting-transcription competitor checked (Otter.ai, Fireflies.ai, Rev.com) bills by **minutes**, not words — so "this is how transcription tools bill" is not a defensible justification; word count is a derived, secondary approximation of duration (~130–150 words/minute), not the industry's actual metered unit. **Defensible framing for a design review: "a variable/proxy-metric allocation per the FinOps Foundation's Allocation capability, analogous to token-based AI-cost allocation and the translation industry's per-word convention" — not "how transcription vendors bill."** (This is elaborated further, with a much larger evidence base, in §6.2 immediately below — the two sections independently converge on the same conclusion.)

---

### 6.2 Prior art: how others solve per-tenant cost attribution (2026-07-17)

Dedicated deep-dive — 131 sub-agents, every claim adversarially verified — specifically on whether systems similar to what Sonic is building already exist, and what to borrow from them. Scope: 5 FinOps/cloud cost-allocation platforms (CloudZero, Vantage, Finout, IBM Cloudability, OpenCost/Kubecost), 6 usage-metering/billing platforms (Metronome, Orb, Lago, m3ter, Togai, Amberflo), 6 LLM-cost-observability tools (Langfuse, Helicone, Portkey, LangSmith, Braintrust, OpenRouter), real published company case studies, and the FinOps Foundation's formal standards (Framework + FOCUS spec). Several early-draft claims were caught fabricating specifics during verification — flagged with ⚠ below, since the corrected facts matter for anything cited from this in a design review.

**The landscape:**
- **FinOps/cloud allocation platforms** (CloudZero, Vantage, Finout, Cloudability, OpenCost/Kubecost) — all enterprise tools for splitting large multi-cloud bills across internal cost centers. Cloudability's **Direct / Shared / Total** cost model and OpenCost's algebraic reconciliation identity (`Total = Workload + Idle + Overhead`) are the two strongest reusable concepts. ⚠ Several vendors' marketed SaaS-integration breadth (Finout's "25+ platforms including MongoDB Atlas, Bedrock, Vertex AI" ) turned out fabricated on verification — real integration lists are narrower and don't include niche vendors like Fathom/HubSpot anyway.
- **Usage-metering/billing platforms** (Metronome, Orb, Lago, m3ter, Togai, Amberflo) — **the single most important finding of this whole research pass**: none of the six document a mechanism for splitting usage that's ambiguous across multiple customers using a proxy signal after the fact. All six *require* the customer/tenant ID already stamped on the raw event at ingestion; their "shared usage" features route or consolidate already-attributed usage, they don't apportion an ambiguous pool. **This confirms Sonic's Fathom/Notion problem has no direct precedent in this entire product category.**
- **LLM-cost-observability tools** (Langfuse, Helicone, Portkey, LangSmith, Braintrust, OpenRouter) — confirmed via Langfuse's own GitHub issue tracker: **Langfuse has no native `organizationId`/tenant field**, exactly the gap this project is already working around via the `sessionId` join. None of the five alternatives have one either — every one solves multi-tenant attribution via free-form metadata/tags/headers, never a first-class field. **Sonic's session-ID-join workaround is the industry-standard workaround, not a gap relative to competitors.** Two patterns worth stealing: Braintrust's published playbook explicitly recommends `customer_id` on *every span, including inside agent-run subspans* — directly validates extending the org_id join down to sub-span level, not just trace level. LangSmith has an explicit mechanism (`usage_metadata.total_cost`) for attaching a manually-computed cost to a non-LLM run (e.g., a tool call) — the pattern to replicate for Sonic's non-token costs (embeddings, containers, tool calls), inside the existing Langfuse instrumentation, not a reason to switch tools.
- **Real case studies** — the standout is **Intercom/Fin**: engineering put cost-per-interaction directly into the same distributed traces used for performance debugging (not a slow warehouse query), because finance caught a real margin-erosion problem via a slow quarterly Snowflake review *before* engineering's real-time signal existed — a concrete lesson to put cost signals in the hot path, not a nightly batch job. **Databricks' own engineering blog** (Feb 2026, honest and directly relevant since Databricks is already in Sonic's stack) states plainly that fully reallocating shared-cluster cost across workspaces/business units is left to the customer to build — not solved out of the box, even by Databricks itself. **Tenerity** (a FinOps Foundation case study) is the closest real-world analog to the Fathom/Notion problem: an engineer extracted tenant IDs from logs and allocated shared infra cost by each tenant's share of request traffic — a genuinely self-computed proxy, deployed as showback specifically to avoid the disputes chargeback invites.
- **Formal FinOps standards** — the Framework's **Allocation capability** formally names three shared-cost distribution approaches (fixed, proportional, proxy metrics) and sanctions **"informed ignore"** (explicitly choosing to centrally budget a shared item rather than force an allocation) as a legitimate alternative. **FOCUS v1.3+** has a "Data Generator-Calculated Split Cost Allocation" schema (`AllocatedMethodId`, `AllocatedRatio`, `UsageUnit`/`UsageQuantity`) that's a ready-made audit-record template — though it's formally scoped to the *vendor* disclosing its own internal split, not a customer like Sonic bolting on an externally-computed proxy (see "genuinely harder" below).

**What's directly reusable — adopt this vocabulary and these patterns rather than inventing Sonic-specific ones:**
- **Direct / Shared / Total cost** as the three states every cost line is in — DB storage bytes and Langfuse per-trace cost are *Direct*; Fathom/Notion/HubSpot are *Shared* until apportioned.
- **Allocation Strategy / Tagging Strategy / Shared Cost Strategy** (FinOps Framework's own three-way decomposition) as the literal section structure for this design doc.
- Name the Fathom/Notion split a **"Variable Proportional allocation using word count as the proxy metric"** — precise, externally-recognizable FinOps language instead of ad hoc description.
- This is **Showback, not Chargeback** by FinOps's own definition (internal visibility, not billing clients) — settles a design question about how much dispute-resistant rigor is actually needed.
- **Reconciliation by construction**: build the allocation engine so a remainder/default bucket always absorbs whatever the proxy doesn't cover, and write `sum(allocated across all orgs) == real vendor bill` as a literal test/invariant from day one — the single most concretely reusable engineering pattern found.
- Store every shared-cost split as a **FOCUS-shaped audit record** (method id, ratio, proxy unit/quantity) even though Sonic sits outside FOCUS's intended role — gives auditability for free.
- Require `org_id` on every Langfuse trace **and sub-span** (Braintrust's rule), plus a manually-set cost field for non-token spans (LangSmith's pattern) for tool-call/pipeline costs.

**Where Sonic's problem is genuinely novel or harder — stated plainly, not force-fit to prior art:**
- The core mechanism needed — splitting one vendor's flat, untagged bill across ~15 orgs using a self-computed proxy — **has no direct precedent in any of the 6 usage-metering platforms surveyed**, confirmed absent, not just under-documented.
- **No credible, named, real-world engineering write-up was found** of any company allocating a flat-fee third-party SaaS tool's cost (a support tool, transcription tool, wiki tool, CRM) across business units using a self-computed usage proxy, despite deliberate searching. Tenerity's case study is the closest, but that's about *internal infrastructure* cost, not a *third-party flat-fee vendor's invoice*. **Treat Sonic's Fathom/Notion proxy work as closer to original design than adaptation of existing practice.**
- FOCUS's one directly-relevant construct doesn't actually fit Sonic's role — it's scoped to the vendor disclosing its own split, not a customer bolting on an externally-computed one after the fact.
- No single FinOps term of art exists for "self-computed usage proxy splitting a vendor's flat bill" — the closest fit is a composite of existing terms (a *Shared Cost Strategy* using a *Proxy Metric* to drive a *Variable Proportional* allocation), not a distinct named concept. Don't search for a magic term that doesn't exist.
- **Content-volume-as-proxy is well precedented for LLM cost** (tokens are the literal billing unit) **but has zero precedent as a proxy for a flat-fee, non-LLM SaaS tool's cost.** Nobody in this research treats word count as a stand-in for a transcription or wiki tool's cost. **The Fathom/Notion word-count proxy is Sonic's own hypothesis to validate empirically, not a technique borrowed from prior art** — flag this explicitly in any design review.

**Recommendation: build custom, don't adopt any surveyed platform.** Four reasons, stated decisively by the research: (1) the FinOps allocation platforms' third-party SaaS coverage is weaker than marketed and doesn't cover niche vendors like Fathom/HubSpot anyway — a custom adaptor would be needed regardless of which platform is bought; (2) usage-metering platforms solve a different problem (customer-facing billing infrastructure) and don't solve the actually-hard part (proxy apportionment) either; (3) **Langfuse is the right call to keep, unchanged** — its January 2026 acquisition by ClickHouse is a non-event (confirmed no roadmap change, still MIT-licensed, self-hosting remains "a first-class path"), and its only genuinely reusable outside ideas (LangSmith's non-token cost field, Braintrust's span-level org_id discipline) are patterns to replicate inside the existing Langfuse instrumentation, not reasons to switch tools; (4) scale doesn't justify the buy — these are enterprise tools priced for company-wide multi-cloud ingestion, not a 15-tenant internal attribution layer on Azure + Langfuse + three flat-billed vendors. The actual build — a Direct/Shared/Total model, a small set of named allocation strategies, a reconciliation invariant, and a FOCUS-shaped audit record per split — is a few weeks of focused engineering using the patterns above, not a platform evaluation.

**Open questions before implementation** (from the research): defensive ceiling for abnormally large Fathom transcripts; how to handle unmatched Fathom speakers (exclude/include/flag); whether Notion nested sub-pages count toward the parent client's total; whether `equation`/media-caption text is worth the engineering effort for v1; whether a Fathom minutes-based cross-check should be computed alongside word count to strengthen the proxy's defensibility; and confirming the exact `fathom_webhook_logs`/`client_meetings`/`client_notion` column names/relationships against engineering (this research took the schema as given from earlier in this session, not re-verified against live DB access).

---

## 7. Decisions already made (from earlier in this conversation, carried forward)

- Canonical tenant unit: **`sonic.organisation` (org_id)**, org-level attribution only (not workspace-level) — `public.client`/legacy system explicitly out of scope for now.
- LLM providers: **mixed** (confirmed by Langfuse data — Anthropic + OpenAI, possibly Azure OpenAI as a third path, TBD).
- Shared-infra allocation key: **proportional to DB storage bytes owned per org** — directly measurable for client-warehouse schemas, per §4.2.
- Reconciliation tolerance: **not yet decided** — deferred until the measured-vs-allocated split is clearer.
- `wellrank` scope: **flagged, unconfirmed** — user to verify separately.
- Third-party vendor scope: **Fathom, Notion, HubSpot, OpenAI containers** confirmed in scope for per-org cost apportionment.
- API/portal access: confirmed **read/report access exists** (this session's live walkthrough), but **Cost Management's actual $ data is empty** — a separate, unresolved blocker.

---

## 8. Immediate next steps

All prod-labeled resource groups now explored at the overview level (§2.1 complete). Third-party vendor cost-API research now complete (§6). Remaining work:

1. **Confirmed blocker, still unresolved: zero dollar figures for VM, DB, AKS, and Databricks.** Cost Management shows no data at all for this subscription — this blocks getting an actual $ number for every Azure resource except what Langfuse independently prices for LLM calls. Two parallel paths: (a) get whoever owns billing to fix Cost Management access/data at the subscription level, (b) in the meantime, pull each resource's SKU/size and cross-reference Azure's public retail pricing for a rough estimate.
2. ~~Provision an OpenAI Project per top-spend org~~ — **superseded**: OpenAI containers folded under AI/LLM (§4.1), tracked via Langfuse like everything else. Open item instead: confirm Langfuse actually captures container/embedding calls as priced observations (see #6 below).
3. Look inside Airbyte's own UI/API (not just the Azure resource shell) for its connection-to-client mapping — the single highest-leverage open question for the Data Pipeline category.
4. Look inside Databricks (jobs/clusters list) for any per-org tagging on jobs or clusters.
5. Confirm whether Azure OpenAI calls are proxied through Langfuse or bypass it (determines whether Langfuse's cost figure is complete for the AI/LLM category).
6. Check for `type: EMBEDDING` observations in Langfuse to see if embedding calls are traced at all.
7. Check `propel-root`, `propel-sonicmcpdev`, `propel-stage`, `sonicdashboard-dev`/`-stage`, `databricks-app`, `databricks-rg-poc-...` (dev/stage/POC variants — lower priority, mainly to rule out surprises).
8. Check the `sonic-new-2k26` and `irona-*` Langfuse projects to understand scope overlap — in particular, confirm whether `sonic-new-2k26` corresponds to `propel-agent-system` and whether it's live production traffic or pre-launch.
9. Confirm what `propel-context-engine`'s Android-crawling infrastructure actually feeds into, and whether it constitutes a cost category the brief's four buckets don't cleanly cover.
10. **New, confirmed live (2026-07-18): find a Data Pipeline signal that covers all 15 orgs, not just the 5 with `reporting_ingestion_runs`.** Either instrument the other 10 orgs' connectors to populate an equivalent table, or find a different universal proxy (e.g. total row count across all client-warehouse tables for that schema, not just the reporting-specific one).
11. **New, confirmed live: exclude `trypropelai` (org 65) and `propelbz` (org 780)** from any real allocation run — these appear to be Propel's own internal/test orgs, not clients, sitting in the same `sonic.organisation` table. Confirm with someone who'd know, then add to the same exclusion list as `wellrank`.

---

## 9. Final allocation plan (synthesis, 2026-07-17)

Pulling §1–§8 together into one per-category formula. Data model throughout: every cost line is **Direct**, **Shared**, or **Total** (Cloudability's framing, §6.2); every Shared split is logged as a FOCUS-shaped record (method, proxy metric, quantity, ratio per org) so the whole system is auditable, not a black box. This is **Showback** (internal visibility), not Chargeback — no dispute-grade rigor needed yet. Every formula below excludes non-Sonic tenants (`wellrank`, confirmed; `irona`, unconfirmed) from the pool before splitting across the 15 Sonic orgs.

**AI / LLM usage — Direct, join required.**
`org_cost = SUM(langfuse.observation.cost_usd) WHERE trace.sessionId → sonic.chat_sessions.id → chat_sessions.org_id = X, for the period`
Langfuse already prices every call correctly (Anthropic + OpenAI, including containers — folded in here, not tracked separately). Open items: confirm embeddings and container/tool calls actually appear as priced Langfuse observations (not yet checked); require `org_id`-resolvable identifiers on every sub-span, not just the trace root (Braintrust's pattern, §6.2), so a nested tool call is attributable even if the trace-level join is ambiguous.

**Infrastructure & compute — split by component.**
- *Client-warehouse storage (Direct/measured):* `org_share = pg_total_relation_size(org's schema) / total measured bytes`, applied to `proddashboarddatabase`'s storage-billing line. Exact, no proxy.
- *Everything else shared (VM, DB compute/IOPS, Function Apps other than the one that could be measured directly, AKS, Databricks) — Shared, Variable Proportional, interim:* `org_share = org_storage_bytes / total_storage_bytes`, applied to the remaining infra $ pool. This reuses the storage-bytes key already chosen as the general allocation proxy rather than inventing a separate one per resource — honest about being a proxy, not a measurement, until finer signals (query-tagging, per-invocation `org_id` logging) are built.
- *Redis (4 instances found) and the extra dedicated Postgres instances (Langfuse's, `propel-analytics`'s):* excluded entirely — internal platform tooling overhead, not Sonic-customer cost, consistent with `final_solution.md`'s own Assumption A12.
- **Still blocked**: there is no real $ total to allocate yet — Cost Management is empty for this whole subscription. This formula is ready; the input it needs isn't, until that's fixed or a SKU-based manual estimate substitutes for it.

**Data pipeline — pending one confirmation, two candidate formulas.**
- If Airbyte connections turn out to be isolated per client (unconfirmed — the single highest-leverage open item): **Direct**, cost read straight from that connection's own resource usage.
- If Airbyte/Databricks compute is genuinely shared across clients on common clusters (more likely, given the AKS/cluster architecture found): **Shared, Variable Proportional** by ingested row count — `org_share = org_rows_ingested / total_rows_ingested`, using the per-schema `reporting_ingestion_runs` tables that already exist (real signal, just decentralized today).

**Third-party / per-seat — three different treatments.**
- *Fathom:* Shared, Variable Proportional by transcript word count. `org_share = org_word_count / total_word_count`, applied to Fathom's flat monthly bill. Full method spec in §6.1. Flagged explicitly (§6.1, §6.2) as Sonic's own unvalidated hypothesis, not an industry-standard technique — instrument and sanity-check against meeting count/duration as a secondary signal.
- *Notion:* Same shape — Shared, Variable Proportional by page/block word count from each org's dedicated database. Full method spec in §6.1. Same "unvalidated hypothesis" caveat applies.
- *HubSpot:* No per-org content object exists to build a proxy from, and it's flat-per-seat regardless. Treat as **Shared, Informed Ignore or coarse spend-share** (allocate by each org's share of *total already-allocated spend across every other category*, the `final_solution.md` shared-platform-fees fallback) — not worth a dedicated proxy. `hubspot_deal_id` is revenue data; keep it out of the cost model entirely.

**What has to happen before this plan produces real numbers**, in priority order: (1) fix or work around the empty Cost Management data — nothing in the Infra/Compute or Data Pipeline formulas has a dollar figure to split without it; (2) confirm Airbyte's connection-to-client isolation, which decides which Data Pipeline formula applies; (3) confirm Langfuse traces embeddings/containers with cost, or build a fallback for whichever it doesn't; (4) implement the Fathom/Notion word-count crawlers per §6.1; (5) get a stakeholder decision on the HubSpot bucketing and on `wellrank`'s/`irona`'s exact exclusion mechanics.
