# Sonic Platform — Database Schema Reference

> **Source database:** `postgres` on `proddashboarddatabase.postgres.database.azure.com` (production)  
> **Generated:** 2026-07-14 · read-only introspection (`pg_catalog` / `information_schema`)  
> **Engine:** PostgreSQL 16.13 on x86_64-pc-linux-gnu

Row counts are **exact** (`count(*)`) as of generation time, except values prefixed with `~`, which are PostgreSQL planner estimates (`pg_class.reltuples`) — used for ETL staging tables (`*_temp_*`) and tables over 3M rows to keep introspection fast. Sizes come from `pg_total_relation_size` (table heap + indexes + TOAST).

## Overview

- **Schemas:** 27
- **Tables:** 301
- **Total rows:** 51,160,813
- **Total size on disk:** 196 GB

### Schemas at a glance

| Schema | Role | Tables | Rows | Size |
|---|---|--:|--:|--:|
| `campaigns` | Campaign builder data | 1 | 11 | 64.0 KB |
| `cron` | pg_cron jobs / run history | 2 | 0 | 40.0 KB |
| `drizzle` | Migration bookkeeping | 1 | 101 | 64.0 KB |
| `kms` | Key management | 6 | 811 | 3.6 MB |
| `propel` | Propel internal | 3 | 0 | 112 KB |
| `public` | Default schema (misc) | 23 | 7,151 | 16.8 MB |
| `sonic` | Core application (agents, tools, sessions, RAG) | 94 | 140,764 | 1.8 GB |
| `tryedencom` | Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data) | 36 | 39,951,361 | 139 GB |
| `hookmusiccom` | Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data) | 23 | 10,303,645 | 55.7 GB |
| `kiaoracom` | Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data) | 23 | 656,149 | 125 MB |
| `weglowapp` | Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data) | 17 | 51,373 | 42.8 MB |
| `struthealthcom` | Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data) | 6 | 14,180 | 10.4 MB |
| `helimedscom` | Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data) | 10 | 17,834 | 9.2 MB |
| `wellrank` | Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data) | 30 | 4,735 | 8.2 MB |
| `mightyquinnsbbqcom` | Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data) | 13 | 11,057 | 6.5 MB |
| `hellomaviecom` | Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data) | 5 | 1,455 | 1.0 MB |
| `fsale` | Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data) | 6 | 168 | 304 KB |
| `swipehealthai` | Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data) | 2 | 18 | 112 KB |

### 20 largest tables

| Table | Rows | Total | Table | Indexes |
|---|--:|--:|--:|--:|
| `tryedencom.mixpanel_events` | ~22,162,096 | 112 GB | 47.8 GB | 7.9 GB |
| `hookmusiccom.mixpanel_events` | ~8,777,107 | 55.5 GB | 10.8 GB | 2.7 GB |
| `tryedencom.mixpanel_events_temp_iorc` | ~2,581,865 | 5.9 GB | 3.8 GB | 0 B |
| `tryedencom.reporting_deliveries` | ~10,566,512 | 5.0 GB | 3.1 GB | 1.9 GB |
| `tryedencom.mixpanel_events_temp_lunr` | ~1,909,896 | 4.5 GB | 2.7 GB | 0 B |
| `tryedencom.mixpanel_events_temp_lbci` | ~367,908 | 3.8 GB | 466 MB | 0 B |
| `tryedencom.mixpanel_events_temp_plsj` | ~1,199,324 | 3.7 GB | 2.1 GB | 0 B |
| `tryedencom.mixpanel_events_temp_ocjk` | ~1,131,612 | 3.2 GB | 2.0 GB | 0 B |
| `sonic.file_chunks` | 72,951 | 1.1 GB | 148 MB | 330 MB |
| `sonic.error` | 2,556 | 307 MB | 3.0 MB | 72.0 KB |
| `sonic.messages` | 18,650 | 274 MB | 18.7 MB | 20.2 MB |
| `hookmusiccom.transformed_customerio_journey_metrics` | 974,884 | 124 MB | 124 MB | 0 B |
| `hookmusiccom.customerio_channel_metrics_sent` | 277,355 | 51.9 MB | 28.0 MB | 23.9 MB |
| `kiaoracom.transformed_customerio_journey_metrics` | 333,182 | 41.8 MB | 41.8 MB | 0 B |
| `hookmusiccom.customerio_channel_metrics_delivered` | 153,248 | 34.6 MB | 20.8 MB | 13.8 MB |
| `sonic.user_memories` | 1,960 | 34.5 MB | 848 KB | 16.6 MB |
| `sonic.embedding` | 3,415 | 29.5 MB | 2.5 MB | 0 B |
| `kiaoracom.customerio_channel_metrics_delivered` | 104,793 | 25.6 MB | 15.5 MB | 10.0 MB |
| `weglowapp.transformed_channels_canvas` | 22,932 | 21.4 MB | 11.2 MB | 10.2 MB |
| `kiaoracom.customerio_channel_metrics_sent` | 107,593 | 21.3 MB | 11.2 MB | 10.1 MB |

---

## Schema detail

### `campaigns`

*Campaign builder data* — 1 tables · 11 rows · 64.0 KB

#### `campaigns.Firesale`

Rows: **11** · Total: 64.0 KB (table 16.0 KB, indexes 16.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | varchar | · | PK |  |
| 2 | `campaign_name` | varchar(255) | ✓ |  |  |
| 3 | `priority` | varchar(50) | ✓ |  |  |
| 4 | `owner` | varchar(100) | ✓ |  |  |
| 5 | `planned_go_live` | varchar(100) | ✓ |  |  |
| 6 | `actual_go_live` | varchar(100) | ✓ |  |  |
| 7 | `initiation_date` | date | ✓ |  |  |
| 8 | `goal` | text | ✓ |  |  |
| 9 | `core_idea` | text | ✓ |  |  |
| 10 | `trigger` | text | ✓ |  |  |
| 11 | `target_segment` | text | ✓ |  |  |
| 12 | `channels` | varchar(255) | ✓ |  |  |
| 13 | `core_kpis` | text | ✓ |  |  |
| 14 | `campaign_stage` | varchar(50) | ✓ |  |  |
| 15 | `attribution_impact` | text | ✓ |  |  |
| 16 | `campaign_id` | varchar(50) | ✓ |  |  |
| 17 | `tat` | varchar(50) | ✓ |  |  |
| 18 | `launch_delay` | varchar(50) | ✓ |  |  |
| 19 | `comments` | text | ✓ |  |  |
| 20 | `tasks` | text | ✓ |  |  |
| 21 | `created_at` | varchar(100) | ✓ |  |  |
| 22 | `updated_at` | varchar(100) | ✓ |  |  |

---

### `cron`

*pg_cron jobs / run history* — 2 tables · 0 rows · 40.0 KB

#### `cron.job`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `jobid` | bigint | · | PK | nextval('cron.jobid_seq'::regclass) |
| 2 | `schedule` | text | · |  |  |
| 3 | `command` | text | · |  |  |
| 4 | `nodename` | text | · |  | 'localhost'::text |
| 5 | `nodeport` | integer | · |  | inet_server_port() |
| 6 | `database` | text | · |  | current_database() |
| 7 | `username` | text | · |  | CURRENT_USER |
| 8 | `active` | boolean | · |  | true |
| 9 | `jobname` | text | ✓ |  |  |

#### `cron.job_run_details`

Rows: **0** · Total: 16.0 KB (table 0 B, indexes 8.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `jobid` | bigint | ✓ |  |  |
| 2 | `runid` | bigint | · | PK | nextval('cron.runid_seq'::regclass) |
| 3 | `job_pid` | integer | ✓ |  |  |
| 4 | `database` | text | ✓ |  |  |
| 5 | `username` | text | ✓ |  |  |
| 6 | `command` | text | ✓ |  |  |
| 7 | `status` | text | ✓ |  |  |
| 8 | `return_message` | text | ✓ |  |  |
| 9 | `start_time` | timestamptz | ✓ |  |  |
| 10 | `end_time` | timestamptz | ✓ |  |  |

---

### `drizzle`

*Migration bookkeeping* — 1 tables · 101 rows · 64.0 KB

#### `drizzle.__drizzle_migrations`

Rows: **101** · Total: 64.0 KB (table 16.0 KB, indexes 16.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('drizzle.__drizzle_migrations… |
| 2 | `hash` | text | · |  |  |
| 3 | `created_at` | bigint | ✓ |  |  |

---

### `kms`

*Key management* — 6 tables · 811 rows · 3.6 MB

#### `kms.api_keys`

Rows: **14** · Total: 80.0 KB (table 8.0 KB, indexes 64.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('kms.api_keys_id_seq'::regclass) |
| 2 | `key` | varchar(500) | · |  |  |
| 3 | `user_id` | integer | · |  |  |
| 4 | `secret_id` | integer | · |  |  |
| 5 | `active` | boolean | ✓ |  | true |
| 6 | `created_at` | timestamptz | ✓ |  | CURRENT_TIMESTAMP |
| 7 | `updated_at` | timestamptz | ✓ |  | CURRENT_TIMESTAMP |
| 8 | `last_used_at` | timestamptz | ✓ |  |  |

#### `kms.mail_templates`

Rows: **1** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('kms.mails_id_seq'::regclass) |
| 2 | `cio_template_id` | varchar | ✓ |  |  |
| 3 | `cio_template_name` | varchar | ✓ |  |  |
| 4 | `subject` | varchar | ✓ |  |  |
| 5 | `from_name` | varchar | ✓ |  |  |
| 6 | `from_mail` | varchar | ✓ |  |  |
| 7 | `active` | boolean | · |  | true |
| 8 | `created_at` | timestamp | · |  | now() |

#### `kms.secrets`

Rows: **252** · Total: 656 KB (table 104 KB, indexes 16.0 KB, toast 536 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('kms.secrets_id_seq'::regclass) |
| 2 | `name` | varchar | · |  |  |
| 3 | `value` | varchar | · |  |  |
| 4 | `description` | varchar | ✓ |  |  |
| 5 | `is_encrypted` | boolean | · |  | true |
| 6 | `user_id` | integer | · |  |  |
| 7 | `active` | boolean | · |  | true |
| 8 | `created_at` | timestamp | · |  | now() |
| 9 | `updated_at` | timestamp | · |  | now() |

#### `kms.secrets_history`

Rows: **237** · Total: 2.7 MB (table 56.0 KB, indexes 16.0 KB, toast 2.6 MB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('kms.secrets_history_id_seq':… |
| 2 | `secret_id` | integer | · |  |  |
| 3 | `name` | varchar(255) | · |  |  |
| 4 | `value` | text | · |  |  |
| 5 | `description` | varchar(500) | ✓ |  |  |
| 6 | `is_encrypted` | boolean | ✓ |  | false |
| 7 | `user_id` | integer | · |  |  |
| 8 | `updated_by` | integer | ✓ |  |  |
| 9 | `created_at` | timestamptz | ✓ |  | now() |
| 10 | `updated_at` | timestamptz | ✓ |  | now() |

#### `kms.shared_secrets`

Rows: **278** · Total: 96.0 KB (table 24.0 KB, indexes 32.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('kms.shared_secrets_id_seq'::… |
| 2 | `secret_id` | integer | · |  |  |
| 3 | `shared_by` | integer | · |  |  |
| 4 | `shared_with` | integer | · |  |  |
| 5 | `created_at` | timestamp | · |  | now() |
| 6 | `updated_at` | timestamp | · |  | now() |
| 7 | `active` | boolean | · |  | true |
| 8 | `access` | varchar | · |  |  |

#### `kms.users`

Rows: **29** · Total: 64.0 KB (table 8.0 KB, indexes 48.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('kms.users_id_seq'::regclass) |
| 2 | `email` | varchar | · |  |  |
| 3 | `name` | varchar | · |  |  |
| 5 | `picture` | varchar | ✓ |  |  |
| 6 | `role` | varchar | · |  | USER |
| 7 | `active` | boolean | · |  | true |
| 8 | `created_at` | timestamp | · |  | now() |
| 9 | `updated_at` | timestamp | · |  | now() |

---

### `propel`

*Propel internal* — 3 tables · 0 rows · 112 KB

#### `propel.messages`

Rows: **0** · Total: 32.0 KB (table 0 B, indexes 24.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('propel.messages_id_seq'::reg… |
| 2 | `message` | text | · |  |  |
| 3 | `chat_id` | uuid | · |  |  |
| 4 | `source` | text | · |  |  |
| 5 | `location` | text | ✓ |  |  |
| 6 | `country` | text | ✓ |  |  |
| 7 | `ip_address` | text | ✓ |  |  |
| 8 | `created_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |
| 9 | `updated_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |

#### `propel.user_events`

Rows: **0** · Total: 64.0 KB (table 0 B, indexes 56.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('propel.user_events_id_seq'::… |
| 2 | `visitor_id` | uuid | · |  |  |
| 3 | `session_id` | varchar(100) | · |  |  |
| 4 | `event` | varchar(100) | ✓ |  |  |
| 5 | `attributes` | jsonb | ✓ |  |  |
| 6 | `timestamp` | timestamp | · |  | CURRENT_TIMESTAMP |

#### `propel.webflow_sites`

Rows: **0** · Total: 16.0 KB (table 0 B, indexes 8.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `site_id` | text | · | PK |  |
| 2 | `access_token` | text | · |  |  |
| 3 | `site_name` | text | ✓ |  |  |
| 4 | `user_id` | text | ✓ |  |  |
| 5 | `config` | jsonb | ✓ |  | '{}'::jsonb |
| 6 | `is_enabled` | boolean | ✓ |  | false |
| 7 | `script_id` | text | ✓ |  |  |
| 8 | `created_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |
| 9 | `updated_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |

---

### `public`

*Default schema (misc)* — 23 tables · 7,151 rows · 16.8 MB

#### `public.agent`

Rows: **9** · Total: 232 KB (table 8.0 KB, indexes 16.0 KB, toast 208 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('agent_id_seq'::regclass) |
| 2 | `name` | text | · |  |  |
| 3 | `system_prompt` | text | ✓ |  |  |
| 4 | `client_id` | integer | ✓ |  |  |
| 5 | `created_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |
| 6 | `updated_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |

#### `public.agent_run_history`

Rows: **1,978** · Total: 816 KB (table 480 KB, indexes 296 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('agent_run_history_id_seq'::r… |
| 2 | `client_id` | integer | · |  |  |
| 3 | `run_id` | varchar | · |  |  |
| 4 | `agent_id` | integer | · |  |  |
| 5 | `run_type` | varchar | ✓ |  |  |
| 6 | `run_name` | varchar | ✓ |  |  |
| 7 | `start_time` | timestamp | ✓ |  |  |
| 8 | `end_time` | timestamp | ✓ |  |  |
| 9 | `parent_run_ids` | json | ✓ |  |  |
| 10 | `child_run_ids` | json | ✓ |  |  |
| 11 | `status` | varchar | ✓ |  |  |
| 12 | `prompt_tokens` | integer | ✓ |  |  |
| 13 | `completion_tokens` | integer | ✓ |  |  |
| 14 | `prompt_cost` | numeric | ✓ |  |  |
| 15 | `completion_cost` | numeric | ✓ |  |  |
| 16 | `metadata` | json | ✓ |  |  |
| 17 | `created_at` | timestamp | · |  | CURRENT_TIMESTAMP |

#### `public.agent_run_history_body`

Rows: **966** · Total: 12.0 MB (table 744 KB, indexes 128 KB, toast 11.1 MB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('agent_run_history_body_id_se… |
| 2 | `run_id` | varchar | · |  |  |
| 3 | `body` | json | · |  |  |
| 4 | `created_at` | timestamp | · |  | CURRENT_TIMESTAMP |

#### `public.chat`

Rows: **26** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('chat_id_seq'::regclass) |
| 2 | `chat_id` | bigint | · |  |  |
| 3 | `title` | text | ✓ |  |  |
| 4 | `created_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |
| 5 | `updated_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |
| 6 | `user_id` | bigint | ✓ |  |  |
| 7 | `client_id` | bigint | ✓ |  |  |

#### `public.client`

Rows: **4** · Total: 288 KB (table 8.0 KB, indexes 32.0 KB, toast 248 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `client_id` | integer | · | PK | nextval('client_client_id_seq'::regcl… |
| 2 | `client_name` | varchar | · |  |  |
| 3 | `createdAt` | timestamp | · |  | now() |
| 4 | `updatedAt` | timestamp | · |  | now() |
| 5 | `prompt` | text | ✓ |  |  |

#### `public.client_space`

Rows: **10** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('client_space_id_seq'::regclass) |
| 2 | `space_id` | integer | · |  |  |
| 3 | `external_space_id` | varchar | · |  |  |
| 4 | `client_id` | integer | · |  |  |
| 5 | `created_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |
| 6 | `updated_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |

#### `public.embedding`

Rows: **60** · Total: 640 KB (table 80.0 KB, indexes 16.0 KB, toast 544 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('embedding_id_seq'::regclass) |
| 2 | `resource_id` | integer | ✓ |  |  |
| 3 | `chunk` | text | · |  |  |
| 4 | `embedding` | vector | · |  |  |
| 5 | `created_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |
| 6 | `updated_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |

#### `public.flagged_message`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('flagged_message_id_seq'::reg… |
| 2 | `message_id` | bigint | · |  |  |
| 3 | `question` | text | ✓ |  |  |
| 4 | `user_comment` | text | ✓ |  |  |
| 5 | `reviewed` | boolean | ✓ |  | false |
| 6 | `marketeer_comment` | text | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |
| 8 | `updated_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |
| 9 | `resolution_type` | text | ✓ |  |  |

#### `public.goal`

Rows: **6** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `goal_id` | uuid | · | PK | uuid_generate_v4() |
| 2 | `goal_name` | varchar | · |  |  |
| 3 | `client_id` | integer | · |  |  |

#### `public.goal_metric`

Rows: **5** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `metric_id` | uuid | · | PK | uuid_generate_v4() |
| 2 | `goal_id` | uuid | · |  |  |
| 3 | `metric_name` | varchar | · |  |  |
| 4 | `associated_events` | jsonb | ✓ |  |  |
| 5 | `created_at` | timestamp | · |  | now() |
| 6 | `updated_at` | timestamp | · |  | now() |

#### `public.installation_store`

Rows: **2** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | text | · | PK |  |
| 2 | `installation` | jsonb | · |  |  |

#### `public.message`

Rows: **55** · Total: 72.0 KB (table 24.0 KB, indexes 16.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('message_id_seq'::regclass) |
| 2 | `message_id` | integer | · |  | nextval('message_message_id_seq'::reg… |
| 3 | `thread_id` | bigint | · |  |  |
| 4 | `source` | text | ✓ |  |  |
| 5 | `content` | text | ✓ |  |  |
| 6 | `attachment` | text | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |
| 8 | `updated_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |
| 9 | `type` | text | ✓ |  |  |

#### `public.module`

Rows: **5** · Total: 40.0 KB (table 8.0 KB, indexes 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `module_id` | integer | · | PK | nextval('module_module_id_seq'::regcl… |
| 2 | `module_name` | varchar(255) | · |  |  |
| 3 | `created_at` | timestamp | · |  | now() |
| 4 | `updated_at` | timestamp | · |  | now() |

#### `public.nugget`

Rows: **8** · Total: 24.0 KB (table 8.0 KB, indexes 16.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `nugget_id` | uuid | · | PK | uuid_generate_v4() |
| 2 | `module_id` | integer | · |  |  |
| 3 | `nugget_name` | varchar(255) | · |  |  |
| 4 | `created_at` | timestamp | · |  | now() |
| 5 | `updated_at` | timestamp | · |  | now() |

#### `public.resource`

Rows: **14** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('resource_id_seq'::regclass) |
| 2 | `location` | text | · |  |  |
| 3 | `agent_id` | integer | ✓ |  |  |
| 4 | `created_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |
| 5 | `updated_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |

#### `public.slack`

Rows: **3,830** · Total: 2.3 MB (table 1.9 MB, indexes 208 KB, toast 152 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('slack_id_seq'::regclass) |
| 2 | `message_type` | text | · |  |  |
| 3 | `message` | text | · |  |  |
| 4 | `slack_thread_id` | text | · |  |  |
| 5 | `slack_user_id` | text | ✓ |  |  |
| 6 | `slack_message_id` | text | ✓ |  |  |
| 7 | `slack_team_id` | text | · |  |  |
| 8 | `slack_channel_id` | text | · |  |  |
| 9 | `tool_tag` | text | ✓ |  |  |
| 10 | `modified_message` | text | ✓ |  |  |
| 11 | `created_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |

#### `public.space`

Rows: **1** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('space_id_seq'::regclass) |
| 2 | `name` | varchar | · |  |  |
| 3 | `created_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |
| 4 | `updated_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |

#### `public.stage`

Rows: **4** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('stage_id_seq'::regclass) |
| 2 | `name` | varchar(255) | · |  |  |
| 3 | `client_id` | integer | · |  |  |
| 4 | `entry_event` | varchar(255) | ✓ |  |  |
| 5 | `exit_event` | varchar(255) | ✓ |  |  |
| 6 | `success_event` | varchar(255) | ✓ |  |  |
| 7 | `entry_event_id` | varchar(255) | ✓ |  |  |
| 8 | `exit_event_id` | varchar(255) | ✓ |  |  |
| 9 | `success_event_id` | varchar(255) | ✓ |  |  |
| 10 | `created_at` | timestamp | · |  | now() |
| 11 | `updated_at` | timestamp | · |  | now() |
| 12 | `attributes` | jsonb | ✓ |  |  |
| 13 | `tag` | varchar | ✓ |  |  |

#### `public.thread`

Rows: **26** · Total: 40.0 KB (table 8.0 KB, indexes 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('thread_id_seq'::regclass) |
| 2 | `thread_id` | bigint | · |  |  |
| 3 | `chat_id` | bigint | · |  |  |
| 4 | `created_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |
| 5 | `updated_at` | timestamp | ✓ |  | CURRENT_TIMESTAMP |

#### `public.token`

Rows: **134** · Total: 96.0 KB (table 48.0 KB, indexes 16.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('token_id_seq'::regclass) |
| 2 | `user_id` | integer | · |  |  |
| 3 | `token` | text | · |  |  |
| 4 | `expiry` | timestamp | · |  |  |
| 5 | `created_at` | timestamp | · |  | now() |
| 6 | `updated_at` | timestamp | · |  | now() |

#### `public.trend`

Rows: **0** · Total: 8.0 KB (table 0 B, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `type` | report_type | ✓ |  |  |
| 2 | `year` | integer | ✓ |  |  |
| 3 | `number` | integer | ✓ |  |  |
| 4 | `trends` | text | ✓ |  |  |
| 5 | `module_id` | integer | ✓ |  |  |
| 6 | `nugget_id` | uuid | ✓ |  |  |
| 7 | `client_id` | integer | ✓ |  |  |

#### `public.user`

Rows: **7** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('user_id_seq'::regclass) |
| 2 | `email` | varchar(255) | · |  |  |
| 3 | `name` | varchar(255) | · |  |  |
| 4 | `hashed_password` | varchar(255) | · |  |  |
| 5 | `is_active` | integer | · |  | 0 |
| 6 | `client_id` | integer | · |  |  |
| 7 | `client_name` | varchar(255) | · |  |  |
| 8 | `created_at` | timestamp | · |  | now() |
| 9 | `updated_at` | timestamp | · |  | now() |
| 10 | `role` | varchar(50) | · |  |  |

#### `public.workflow_run_history`

Rows: **1** · Total: 16.0 KB (table 8.0 KB, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `q` | varchar | ✓ |  |  |
| 2 | `a` | varchar | ✓ |  |  |
| 3 | `c` | varchar | ✓ |  |  |
| 4 | `d` | varchar | ✓ |  |  |
| 5 | `w` | varchar | ✓ |  |  |

---

### `sonic`

*Core application (agents, tools, sessions, RAG)* — 94 tables · 140,764 rows · 1.8 GB

#### `sonic.agents`

Rows: **29** · Total: 216 KB (table 16.0 KB, indexes 48.0 KB, toast 152 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.agents_id_seq'::regclass) |
| 2 | `name` | text | · |  |  |
| 3 | `is_active` | boolean | ✓ |  | true |
| 4 | `created_at` | timestamptz | ✓ |  | now() |
| 5 | `updated_at` | timestamptz | ✓ |  | now() |
| 6 | `type` | varchar(20) | · |  | 'agent'::character varying |
| 7 | `description` | text | ✓ |  |  |
| 8 | `prompt_key` | varchar(100) | ✓ |  |  |
| 9 | `enabled_agent_tools` | text[] | ✓ |  |  |
| 10 | `config` | jsonb | ✓ |  | '{}'::jsonb |

#### `sonic.api_acl`

Rows: **62** · Total: 40.0 KB (table 8.0 KB, indexes 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.api_acl_id_seq'::regcl… |
| 2 | `method` | varchar(50) | · |  |  |
| 3 | `api` | varchar(255) | · |  |  |
| 4 | `category` | varchar(50) | · |  |  |
| 5 | `sub_category` | varchar(50) | · |  |  |
| 6 | `allow_roles` | varchar(50) | · |  |  |
| 7 | `active` | boolean | · |  | true |
| 8 | `created_at` | timestamptz | · |  | now() |
| 9 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.brand_assets`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.brand_assets_id_seq'::… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `workspace_id` | integer | · |  |  |
| 4 | `kind` | varchar(20) | ✓ |  |  |
| 5 | `source` | varchar(30) | ✓ |  |  |
| 6 | `generator` | varchar(20) | ✓ |  |  |
| 7 | `blob_path` | text | · |  |  |
| 8 | `url` | text | ✓ |  |  |
| 9 | `mime_type` | varchar(100) | ✓ |  |  |
| 10 | `width` | integer | ✓ |  |  |
| 11 | `height` | integer | ✓ |  |  |
| 12 | `file_size` | integer | ✓ |  |  |
| 13 | `source_url` | text | ✓ |  |  |
| 14 | `caption` | text | ✓ |  |  |
| 15 | `alt` | text | ✓ |  |  |
| 16 | `active` | boolean | · |  | true |
| 17 | `created_at` | timestamptz | ✓ |  | now() |
| 18 | `updated_at` | timestamptz | ✓ |  | now() |

#### `sonic.brand_context`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.brand_context_id_seq':… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `workspace_id` | integer | · |  |  |
| 4 | `brand_context_content` | text | · |  |  |
| 5 | `lifecycle_priorities_content` | text | · |  |  |
| 6 | `created_by` | integer | · |  |  |
| 7 | `updated_by` | integer | · |  |  |
| 8 | `created_at` | timestamptz | · |  | now() |
| 9 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.brand_profile`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.brand_profile_id_seq':… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `workspace_id` | integer | · |  |  |
| 4 | `logos` | jsonb | ✓ |  |  |
| 5 | `colors` | jsonb | ✓ |  |  |
| 6 | `fonts` | jsonb | ✓ |  |  |
| 7 | `tone` | jsonb | ✓ |  |  |
| 8 | `aesthetic` | text | ✓ |  |  |
| 9 | `source` | varchar(30) | ✓ |  |  |
| 10 | `generated_at` | timestamptz | ✓ |  |  |
| 11 | `created_by` | integer | ✓ |  |  |
| 12 | `updated_by` | integer | ✓ |  |  |
| 13 | `created_at` | timestamptz | ✓ |  | now() |
| 14 | `updated_at` | timestamptz | ✓ |  | now() |

#### `sonic.caniemail_data`

Rows: **24** · Total: 3.5 MB (table 8.0 KB, indexes 32.0 KB, toast 3.4 MB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.caniemail_data_id_seq'… |
| 2 | `payload` | jsonb | · |  |  |
| 3 | `fetched_at` | timestamptz | · |  |  |
| 4 | `version` | varchar(50) | ✓ |  |  |

#### `sonic.category`

Rows: **10** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.category_id_seq'::regc… |
| 2 | `industry_name` | text | · |  |  |
| 3 | `created_by` | integer | ✓ |  |  |
| 4 | `created_at` | timestamptz | · |  | now() |
| 5 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.category_learnings`

Rows: **1** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.category_learnings_v2_… |
| 2 | `category_id` | integer | · |  |  |
| 3 | `topic` | text | · |  |  |
| 4 | `learning` | text | · |  |  |
| 5 | `confidence` | varchar(10) | · |  | 'medium'::character varying |
| 6 | `source_learning_id` | integer | ✓ |  |  |
| 7 | `graduated_by` | integer | ✓ |  |  |
| 8 | `created_at` | timestamptz | · |  | now() |
| 9 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.chat`

Rows: **0** · Total: 16.0 KB (table 0 B, indexes 8.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.chat_id_seq'::regclass) |
| 2 | `name` | text | · |  |  |
| 3 | `created_at` | timestamptz | ✓ |  | now() |
| 4 | `updated_at` | timestamptz | ✓ |  | now() |

#### `sonic.chat_sessions`

Rows: **1,556** · Total: 880 KB (table 512 KB, indexes 328 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `chat_id` | varchar(255) | · |  |  |
| 3 | `user_id` | integer | · |  |  |
| 4 | `workspace_id` | integer | · |  |  |
| 5 | `org_id` | integer | · |  |  |
| 6 | `agent_id` | integer | ✓ |  | 3 |
| 7 | `status` | varchar(20) | · |  | 'active'::character varying |
| 8 | `model` | varchar(100) | ✓ |  |  |
| 9 | `turn_count` | integer | · |  | 0 |
| 10 | `last_message_id` | integer | ✓ |  |  |
| 11 | `rolling_summary` | text | ✓ |  |  |
| 12 | `token_budget` | jsonb | ✓ |  |  |
| 13 | `last_active_at` | timestamptz | · |  | now() |
| 14 | `created_at` | timestamptz | · |  | now() |
| 15 | `updated_at` | timestamptz | · |  | now() |
| 16 | `provider` | varchar(50) | ✓ |  |  |
| 17 | `mode` | varchar(20) | ✓ |  |  |
| 18 | `compaction_state` | jsonb | ✓ |  | '{}'::jsonb |
| 19 | `total_message_count` | integer | ✓ |  | 0 |
| 20 | `last_compacted_message_id` | integer | ✓ |  |  |
| 21 | `compaction_version` | integer | ✓ |  | 0 |
| 22 | `current_sandbox_id` | varchar(255) | ✓ |  |  |
| 23 | `sandbox_history` | jsonb | · |  | '[]'::jsonb |
| 24 | `parent_session_id` | uuid | ✓ |  |  |
| 25 | `prompt_epoch` | integer | · |  | 0 |

#### `sonic.chat_shares`

Rows: **30** · Total: 72.0 KB (table 24.0 KB, indexes 16.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.chat_shares_id_seq'::r… |
| 2 | `chat_id` | varchar(255) | · |  |  |
| 3 | `secret_token` | varchar(256) | · |  |  |
| 4 | `active` | boolean | · |  | true |
| 5 | `validity` | timestamptz | ✓ |  |  |
| 6 | `shared_url` | text | ✓ |  |  |
| 7 | `created_by` | integer | · |  |  |
| 8 | `updated_by` | integer | · |  |  |
| 9 | `created_at` | timestamptz | ✓ |  | now() |
| 10 | `updated_at` | timestamptz | ✓ |  | now() |
| 11 | `recipients` | jsonb | ✓ |  | '[]'::jsonb |

#### `sonic.chats`

Rows: **1,317** · Total: 3.2 MB (table 792 KB, indexes 920 KB, toast 1.5 MB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | varchar(255) | · | PK |  |
| 2 | `name` | text | · |  |  |
| 3 | `workspace_id` | integer | · |  |  |
| 4 | `user_id` | integer | · |  |  |
| 5 | `agent_id` | integer | ✓ |  | 3 |
| 6 | `project_id` | integer | ✓ |  |  |
| 7 | `created_at` | timestamptz | ✓ |  | now() |
| 8 | `updated_at` | timestamptz | ✓ |  | now() |
| 9 | `active` | boolean | · |  | true |
| 11 | `metadata` | jsonb | ✓ |  |  |
| 12 | `search_tsv` | tsvector | ✓ |  |  |

#### `sonic.client_connection`

Rows: **9** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.client_connection_id_s… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `connection_string` | text | · |  |  |
| 4 | `active` | boolean | · |  | true |
| 5 | `created_at` | timestamptz | · |  | now() |
| 6 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.client_meeting_learnings`

Rows: **469** · Total: 376 KB (table 264 KB, indexes 80.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.client_meeting_learnin… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `meeting_id` | integer | ✓ |  |  |
| 4 | `meeting_name` | text | · |  | ''::text |
| 5 | `meeting_date` | text | · |  | ''::text |
| 6 | `learning_type` | varchar(20) | · |  |  |
| 7 | `topic` | text | · |  |  |
| 8 | `learning` | text | · |  |  |
| 9 | `confidence` | varchar(10) | · |  | 'medium'::character varying |
| 10 | `status` | varchar(20) | · |  | 'in-review'::character varying |
| 11 | `graduated_at` | timestamptz | ✓ |  |  |
| 12 | `graduated_by` | integer | ✓ |  |  |
| 13 | `created_at` | timestamptz | · |  | now() |
| 14 | `updated_at` | timestamptz | · |  | now() |
| 15 | `meeting_link` | text | ✓ |  |  |

#### `sonic.client_meetings`

Rows: **518** · Total: 12.9 MB (table 672 KB, indexes 88.0 KB, toast 12.2 MB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.client_meetings_id_seq… |
| 2 | `org_id` | integer | ✓ |  |  |
| 3 | `meeting_id` | varchar(255) | · |  |  |
| 4 | `meeting_title` | text | · |  |  |
| 5 | `meeting_date` | timestamptz | · |  |  |
| 6 | `meeting_type` | varchar(50) | ✓ |  | 'general'::character varying |
| 7 | `participants` | jsonb | ✓ |  |  |
| 8 | `raw_payload_json` | jsonb | · |  |  |
| 9 | `azure_blob_path` | text | ✓ |  |  |
| 10 | `azure_sync_status` | varchar(20) | ✓ |  | 'pending'::character varying |
| 11 | `vector_embedding_status` | varchar(20) | ✓ |  | 'pending'::character varying |
| 12 | `vector_space_id` | varchar(255) | ✓ |  |  |
| 13 | `created_at` | timestamptz | · |  | now() |
| 14 | `updated_at` | timestamptz | · |  | now() |
| 15 | `selected` | boolean | · |  | false |

#### `sonic.client_notion`

Rows: **15** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.client_notion_id_seq':… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `domain` | varchar(255) | · |  |  |
| 4 | `notion_database_id` | text | · |  |  |
| 5 | `notion_client_page_id` | text | · |  |  |
| 6 | `notion_knowledge_library_id` | text | · |  |  |
| 7 | `created_at` | timestamptz | · |  | now() |
| 8 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.communication_request`

Rows: **0** · Total: 8.0 KB (table 0 B, indexes 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.communication_request_… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `workspace_id` | integer | · |  |  |
| 4 | `created_by` | integer | · |  |  |
| 5 | `request_type` | varchar(50) | · |  |  |
| 6 | `communication_type` | varchar(50) | · |  |  |
| 7 | `communication_requested_at` | timestamptz | · |  | now() |
| 8 | `status` | varchar(50) | · |  | 'pending'::character varying |
| 9 | `notes` | varchar(255) | ✓ |  |  |
| 10 | `created_at` | timestamptz | · |  | now() |
| 11 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.connection`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.connection_id_seq'::re… |
| 2 | `connector_id` | integer | · |  |  |
| 3 | `destination_id` | integer | · |  |  |
| 4 | `created_by` | integer | · |  |  |
| 5 | `credentials` | jsonb | · |  |  |
| 6 | `status` | varchar(50) | · |  | 'pending'::character varying |
| 7 | `active` | boolean | · |  | true |
| 8 | `created_at` | timestamptz | · |  | now() |
| 9 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.connector`

Rows: **113** · Total: 88.0 KB (table 32.0 KB, indexes 16.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.connector_id_seq'::reg… |
| 2 | `tool_id` | integer | · |  |  |
| 3 | `org_id` | integer | · |  |  |
| 4 | `workspace_id` | integer | · |  |  |
| 5 | `name` | varchar(50) | · |  |  |
| 6 | `type` | varchar(50) | · |  |  |
| 7 | `config` | jsonb | · |  |  |
| 8 | `active` | boolean | · |  | true |
| 9 | `created_at` | timestamptz | · |  | now() |
| 10 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.context_files`

Rows: **74** · Total: 192 KB (table 112 KB, indexes 48.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.context_files_id_seq':… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `workspace_id` | integer | · |  |  |
| 4 | `context_type` | varchar(50) | · |  |  |
| 5 | `file_name` | varchar(255) | · |  |  |
| 6 | `original_name` | varchar(255) | · |  |  |
| 7 | `blob_path` | text | · |  |  |
| 8 | `blob_url` | text | · |  |  |
| 9 | `public_url` | text | · |  |  |
| 10 | `signed_url` | text | ✓ |  |  |
| 11 | `signed_url_expiry` | timestamptz | ✓ |  |  |
| 12 | `mime_type` | varchar(100) | · |  |  |
| 13 | `file_size` | integer | · |  |  |
| 14 | `vector_store_id` | varchar(255) | ✓ |  |  |
| 15 | `openai_file_id` | varchar(255) | ✓ |  |  |
| 16 | `vector_status` | varchar(20) | ✓ |  | 'pending'::character varying |
| 17 | `notion_page_id` | text | ✓ |  |  |
| 18 | `notion_sync_status` | varchar(20) | ✓ |  | 'pending'::character varying |
| 19 | `uploaded_by` | integer | · |  |  |
| 20 | `active` | boolean | · |  | true |
| 21 | `created_at` | timestamptz | · |  | now() |
| 22 | `updated_at` | timestamptz | · |  | now() |
| 23 | `run_id` | text | ✓ |  |  |
| 24 | `created_by` | varchar(255) | ✓ |  |  |

#### `sonic.context_segments`

Rows: **702** · Total: 11.6 MB (table 1.3 MB, indexes 5.0 MB, toast 5.3 MB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `chat_id` | varchar(255) | · |  |  |
| 3 | `session_id` | uuid | ✓ |  |  |
| 4 | `segment_type` | varchar(20) | · |  |  |
| 5 | `message_id_start` | integer | · |  |  |
| 6 | `message_id_end` | integer | · |  |  |
| 7 | `message_count` | integer | · |  |  |
| 8 | `summary_text` | text | · |  |  |
| 9 | `summary_tokens` | integer | · |  |  |
| 10 | `decisions` | jsonb | ✓ |  | '[]'::jsonb |
| 11 | `key_data` | jsonb | ✓ |  | '[]'::jsonb |
| 12 | `unresolved` | jsonb | ✓ |  | '[]'::jsonb |
| 13 | `tool_results_digest` | jsonb | ✓ |  | '[]'::jsonb |
| 14 | `embedding` | vector | ✓ |  |  |
| 15 | `parent_segment_id` | uuid | ✓ |  |  |
| 16 | `quality_score` | real | ✓ |  |  |
| 17 | `compression_ratio` | real | ✓ |  |  |
| 18 | `compaction_tier` | integer | · |  |  |
| 19 | `version` | integer | · |  | 1 |
| 20 | `is_active` | boolean | · |  | true |
| 21 | `created_at` | timestamptz | · |  | now() |
| 22 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.context_version`

Rows: **53** · Total: 96.0 KB (table 24.0 KB, indexes 32.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `org_id` | integer | · |  |  |
| 3 | `workspace_id` | integer | · |  |  |
| 4 | `context_type` | varchar(100) | · |  |  |
| 5 | `run_id` | text | ✓ |  |  |
| 6 | `is_active` | boolean | · |  | false |
| 7 | `accumulated_blob_url` | text | ✓ |  |  |
| 8 | `blob_directory_url` | text | ✓ |  |  |
| 9 | `created_by` | varchar(50) | ✓ |  | 'agent'::character varying |
| 10 | `created_at` | timestamptz | · |  | now() |
| 11 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.customerio_master_experiments`

Rows: **112** · Total: 296 KB (table 256 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | text | · |  |  |
| 2 | `experiment_id` | text | · | PK |  |
| 3 | `campaign_type` | text | ✓ |  |  |
| 4 | `campaign_id` | integer | ✓ |  |  |
| 5 | `campaign_status` | text | ✓ |  |  |
| 6 | `experiment_name` | text | ✓ |  |  |
| 7 | `goal` | text | ✓ |  |  |
| 8 | `hypothesis` | text | ✓ |  |  |
| 9 | `lifecycle_bucket` | text | ✓ |  |  |
| 10 | `growth_model` | text | ✓ |  |  |
| 11 | `trigger_type` | text | ✓ |  |  |
| 12 | `trigger_event_name` | text | ✓ |  |  |
| 13 | `client_id` | integer | · |  |  |
| 14 | `client_name` | text | · |  |  |
| 15 | `industry` | text | ✓ |  |  |
| 16 | `sub_industry` | text | ✓ |  |  |
| 17 | `business_model` | text | ✓ |  |  |
| 18 | `value_proposition` | text | ✓ |  |  |
| 19 | `average_selling_price` | double | ✓ |  |  |
| 20 | `competitors` | text | ✓ |  |  |
| 21 | `segment_size` | bigint | ✓ |  |  |
| 22 | `segment_age_min` | integer | ✓ |  |  |
| 23 | `segment_age_max` | integer | ✓ |  |  |
| 24 | `segment_gender` | text | ✓ |  |  |
| 25 | `segment_location_value` | text | ✓ |  |  |
| 26 | `behavior_orders_30d_past_avg` | double | ✓ |  |  |
| 27 | `behavior_sessions_30d_past_avg` | double | ✓ |  |  |
| 28 | `behavior_days_since_last_order_median` | integer | ✓ |  |  |
| 29 | `behavior_revenue_total_past` | double | ✓ |  |  |
| 30 | `total_events_count_30d_past` | bigint | · |  |  |
| 31 | `total_events_avg_30d_past` | double | ✓ |  |  |
| 32 | `behavior_churn_risk_band` | text | ✓ |  |  |
| 33 | `psychology_map` | text | ✓ |  |  |
| 34 | `journey_total_steps` | integer | ✓ |  |  |
| 35 | `step_in_journey` | integer | ✓ |  |  |
| 36 | `send_time_of_day_bucket` | text | ✓ |  |  |
| 37 | `attribution_window` | text | ✓ |  |  |
| 38 | `channel_mix_order` | text | ✓ |  |  |
| 39 | `channel` | text | · |  |  |
| 40 | `channel_position_in_mix` | bigint | ✓ |  |  |
| 41 | `subject_line` | text | ✓ |  |  |
| 42 | `main_message_excerpt` | text | ✓ |  |  |
| 43 | `emotional_sentiment_subject` | text | ✓ |  |  |
| 44 | `emotional_sentiment_content` | text | ✓ |  |  |
| 45 | `visual_style` | text | ✓ |  |  |
| 46 | `call_to_action_text` | text | ✓ |  |  |
| 47 | `offer_type` | text | ✓ |  |  |
| 48 | `offer_value_amount` | double | ✓ |  |  |
| 49 | `sent` | bigint | · |  |  |
| 50 | `delivered` | bigint | · |  |  |
| 51 | `opened` | bigint | · |  |  |
| 52 | `clicked` | bigint | · |  |  |
| 53 | `unique_recipients` | bigint | ✓ |  |  |
| 54 | `open_pct` | double | · |  |  |
| 55 | `click_rate` | double | · |  |  |
| 56 | `converted` | bigint | · |  |  |
| 57 | `revenue` | double | ✓ |  |  |
| 58 | `conversion_pct` | double | ✓ |  |  |
| 59 | `uplift_converted_pct` | double | ✓ |  |  |
| 60 | `uplift_retention_pct` | double | ✓ |  |  |
| 61 | `uplift_d1_retention` | double | ✓ |  |  |
| 62 | `uplift_d7_retention` | double | ✓ |  |  |
| 63 | `uplift_d30_retention` | double | ✓ |  |  |
| 64 | `uplift_session_count` | double | ✓ |  |  |
| 65 | `uplift_churn_30d_post` | double | ✓ |  |  |
| 66 | `cep_name` | text | · |  |  |
| 67 | `experiment_start_at` | timestamptz | ✓ |  |  |
| 68 | `campaign_start_at` | timestamptz | ✓ |  |  |
| 69 | `row_computed_at` | timestamptz | · |  |  |
| 70 | `created_at` | timestamptz | ✓ |  |  |
| 71 | `updated_at` | timestamptz | ✓ |  |  |

#### `sonic.customerio_master_experiments_staging`

Rows: **137** · Total: 280 KB (table 256 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | text | · |  |  |
| 2 | `experiment_id` | text | · | PK |  |
| 3 | `campaign_type` | text | ✓ |  |  |
| 4 | `campaign_id` | integer | ✓ |  |  |
| 5 | `campaign_status` | text | ✓ |  |  |
| 6 | `experiment_name` | text | ✓ |  |  |
| 7 | `goal` | text | ✓ |  |  |
| 8 | `hypothesis` | text | ✓ |  |  |
| 9 | `lifecycle_bucket` | text | ✓ |  |  |
| 10 | `growth_model` | text | ✓ |  |  |
| 11 | `trigger_type` | text | ✓ |  |  |
| 12 | `trigger_event_name` | text | ✓ |  |  |
| 13 | `client_id` | integer | · |  |  |
| 14 | `client_name` | text | · |  |  |
| 15 | `industry` | text | ✓ |  |  |
| 16 | `sub_industry` | text | ✓ |  |  |
| 17 | `business_model` | text | ✓ |  |  |
| 18 | `value_proposition` | text | ✓ |  |  |
| 19 | `average_selling_price` | double | ✓ |  |  |
| 20 | `competitors` | text | ✓ |  |  |
| 21 | `segment_size` | bigint | ✓ |  |  |
| 22 | `segment_age_min` | integer | ✓ |  |  |
| 23 | `segment_age_max` | integer | ✓ |  |  |
| 24 | `segment_gender` | text | ✓ |  |  |
| 25 | `segment_location_value` | text | ✓ |  |  |
| 26 | `behavior_orders_30d_past_avg` | double | ✓ |  |  |
| 27 | `behavior_sessions_30d_past_avg` | double | ✓ |  |  |
| 28 | `behavior_days_since_last_order_median` | integer | ✓ |  |  |
| 29 | `behavior_revenue_total_past` | double | ✓ |  |  |
| 30 | `total_events_count_30d_past` | bigint | · |  |  |
| 31 | `total_events_avg_30d_past` | double | ✓ |  |  |
| 32 | `behavior_churn_risk_band` | text | ✓ |  |  |
| 33 | `psychology_map` | text | ✓ |  |  |
| 34 | `journey_total_steps` | integer | ✓ |  |  |
| 35 | `step_in_journey` | integer | ✓ |  |  |
| 36 | `send_time_of_day_bucket` | text | ✓ |  |  |
| 37 | `attribution_window` | text | ✓ |  |  |
| 38 | `channel_mix_order` | text | ✓ |  |  |
| 39 | `channel` | text | · |  |  |
| 40 | `channel_position_in_mix` | bigint | ✓ |  |  |
| 41 | `subject_line` | text | ✓ |  |  |
| 42 | `main_message_excerpt` | text | ✓ |  |  |
| 43 | `emotional_sentiment_subject` | text | ✓ |  |  |
| 44 | `emotional_sentiment_content` | text | ✓ |  |  |
| 45 | `visual_style` | text | ✓ |  |  |
| 46 | `call_to_action_text` | text | ✓ |  |  |
| 47 | `offer_type` | text | ✓ |  |  |
| 48 | `offer_value_amount` | double | ✓ |  |  |
| 49 | `sent` | bigint | · |  |  |
| 50 | `delivered` | bigint | · |  |  |
| 51 | `opened` | bigint | · |  |  |
| 52 | `clicked` | bigint | · |  |  |
| 53 | `unique_recipients` | bigint | ✓ |  |  |
| 54 | `open_pct` | double | · |  |  |
| 55 | `click_rate` | double | · |  |  |
| 56 | `converted` | bigint | · |  |  |
| 57 | `revenue` | double | ✓ |  |  |
| 58 | `conversion_pct` | double | ✓ |  |  |
| 59 | `uplift_converted_pct` | double | ✓ |  |  |
| 60 | `uplift_retention_pct` | double | ✓ |  |  |
| 61 | `uplift_d1_retention` | double | ✓ |  |  |
| 62 | `uplift_d7_retention` | double | ✓ |  |  |
| 63 | `uplift_d30_retention` | double | ✓ |  |  |
| 64 | `uplift_session_count` | double | ✓ |  |  |
| 65 | `uplift_churn_30d_post` | double | ✓ |  |  |
| 66 | `cep_name` | text | · |  |  |
| 67 | `experiment_start_at` | timestamptz | ✓ |  |  |
| 68 | `campaign_start_at` | timestamptz | ✓ |  |  |
| 69 | `row_computed_at` | timestamptz | · |  |  |
| 70 | `created_at` | timestamptz | · |  |  |
| 71 | `updated_at` | timestamptz | · |  |  |

#### `sonic.design_brand`

Rows: **9** · Total: 152 KB (table 24.0 KB, indexes 48.0 KB, toast 80.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('sonic.design_brand_id_seq'::… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `slug` | varchar(64) | · |  |  |
| 4 | `name` | varchar(255) | · |  |  |
| 5 | `url` | text | ✓ |  |  |
| 6 | `website_urls` | jsonb | · |  | '[]'::jsonb |
| 7 | `esp_config` | jsonb | · |  | '{}'::jsonb |
| 8 | `footer_verbatim_html` | text | ✓ |  |  |
| 9 | `manifest` | jsonb | · |  | '{}'::jsonb |
| 10 | `spine` | jsonb | ✓ |  |  |
| 11 | `build_status` | varchar(32) | · |  | 'unconfigured'::character varying |
| 12 | `last_build_task_id` | uuid | ✓ |  |  |
| 13 | `created_by` | integer | ✓ |  |  |
| 14 | `updated_by` | integer | ✓ |  |  |
| 15 | `created_at` | timestamptz | · |  | now() |
| 16 | `updated_at` | timestamptz | · |  | now() |
| 17 | `design_mode_enabled` | boolean | · |  | false |

#### `sonic.design_brand_asset`

Rows: **505** · Total: 552 KB (table 432 KB, indexes 88.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('sonic.design_brand_asset_id_… |
| 2 | `brand_id` | bigint | · |  |  |
| 3 | `s_no` | integer | · |  |  |
| 4 | `name` | text | ✓ |  |  |
| 5 | `link` | text | ✓ |  |  |
| 6 | `category` | varchar(128) | ✓ |  |  |
| 7 | `description` | text | ✓ |  |  |
| 8 | `ratio` | varchar(64) | ✓ |  |  |
| 9 | `pixel_width` | varchar(128) | ✓ |  |  |
| 10 | `hex_palette` | text | ✓ |  |  |
| 11 | `swatch` | varchar(32) | ✓ |  |  |
| 12 | `placement` | text | ✓ |  |  |
| 13 | `blend_notes` | text | ✓ |  |  |
| 14 | `orientation` | varchar(32) | ✓ |  |  |
| 15 | `scale_factor` | varchar(16) | ✓ |  |  |
| 16 | `transparency` | varchar(32) | ✓ |  |  |
| 17 | `dark_mode_safe` | varchar(32) | ✓ |  |  |
| 18 | `animated` | boolean | · |  | false |
| 19 | `source` | varchar(16) | · |  | 'excel'::character varying |
| 20 | `source_upload_id` | bigint | ✓ |  |  |
| 21 | `updated_by` | integer | ✓ |  |  |
| 22 | `updated_at` | timestamptz | · |  | now() |
| 23 | `generated_from_artifact_id` | integer | ✓ |  |  |

#### `sonic.design_brand_asset_library_upload`

Rows: **10** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('sonic.design_brand_asset_lib… |
| 2 | `brand_id` | bigint | · |  |  |
| 3 | `version_number` | integer | · |  |  |
| 4 | `blob_url` | text | · |  |  |
| 5 | `blob_path` | text | · |  |  |
| 6 | `file_name` | varchar(255) | · |  |  |
| 7 | `parsed_asset_count` | integer | · |  | 0 |
| 8 | `upload_mode` | varchar(32) | · |  |  |
| 9 | `uploaded_by` | integer | ✓ |  |  |
| 10 | `uploaded_at` | timestamptz | · |  | now() |

#### `sonic.design_brand_email_input`

Rows: **74** · Total: 144 KB (table 80.0 KB, indexes 32.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('sonic.design_brand_email_inp… |
| 2 | `brand_id` | bigint | · |  |  |
| 3 | `display_name` | varchar(255) | ✓ |  |  |
| 4 | `html_blob_url` | text | ✓ |  |  |
| 5 | `html_blob_path` | text | ✓ |  |  |
| 6 | `image_blob_url` | text | ✓ |  |  |
| 7 | `image_blob_path` | text | ✓ |  |  |
| 8 | `uploaded_by` | integer | ✓ |  |  |
| 9 | `uploaded_at` | timestamptz | · |  | now() |

#### `sonic.design_brand_email_ref`

Rows: **72** · Total: 144 KB (table 56.0 KB, indexes 48.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('sonic.design_brand_email_ref… |
| 2 | `brand_id` | bigint | · |  |  |
| 3 | `email_input_id` | bigint | · |  |  |
| 4 | `email_id` | varchar(128) | · |  |  |
| 5 | `lifecycle_stage` | varchar(64) | ✓ |  |  |
| 6 | `layout_type` | varchar(64) | ✓ |  |  |
| 7 | `email_type` | varchar(128) | ✓ |  |  |
| 8 | `keywords` | jsonb | · |  | '[]'::jsonb |
| 9 | `summary` | text | ✓ |  |  |
| 10 | `pattern_ids` | jsonb | · |  | '[]'::jsonb |
| 11 | `bytes` | integer | ✓ |  |  |
| 12 | `html_chars` | integer | ✓ |  |  |
| 13 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.design_brand_work_output`

Rows: **48** · Total: 328 KB (table 24.0 KB, indexes 48.0 KB, toast 256 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('sonic.design_brand_work_outp… |
| 2 | `brand_id` | bigint | · |  |  |
| 3 | `stage` | varchar(32) | · |  |  |
| 4 | `op_name` | varchar(64) | · |  |  |
| 5 | `payload` | jsonb | · |  |  |
| 6 | `generated_at` | timestamptz | · |  | now() |

#### `sonic.design_grammar_section`

Rows: **114** · Total: 88.0 KB (table 16.0 KB, indexes 48.0 KB, toast 24.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('sonic.design_grammar_section… |
| 2 | `brand_id` | bigint | · |  |  |
| 3 | `section_id` | varchar(64) | · |  |  |
| 4 | `active_version_id` | bigint | ✓ |  |  |
| 5 | `display_order` | integer | · |  | 0 |
| 6 | `in_prompt` | boolean | · |  | false |
| 7 | `created_at` | timestamptz | · |  | now() |
| 8 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.design_grammar_section_version`

Rows: **282** · Total: 592 KB (table 200 KB, indexes 32.0 KB, toast 360 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('sonic.design_grammar_section… |
| 2 | `section_pk` | bigint | · |  |  |
| 3 | `version_number` | integer | · |  |  |
| 4 | `title` | varchar(255) | ✓ |  |  |
| 5 | `summary` | text | ✓ |  |  |
| 6 | `body_md` | text | · |  |  |
| 7 | `token_estimate` | integer | ✓ |  |  |
| 8 | `edit_reason` | text | ✓ |  |  |
| 9 | `created_by` | integer | ✓ |  |  |
| 10 | `created_at` | timestamptz | · |  | now() |

#### `sonic.destination`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.destination_id_seq'::r… |
| 2 | `name` | varchar(50) | · |  |  |
| 3 | `type` | varchar(50) | · |  |  |
| 4 | `notes` | text | ✓ |  |  |
| 5 | `active` | boolean | · |  | true |
| 6 | `created_at` | timestamptz | · |  | now() |
| 7 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.email_design_templates`

Rows: **1** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.email_design_templates… |
| 2 | `name` | varchar(80) | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `sections` | jsonb | · |  |  |
| 5 | `is_default` | boolean | · |  | false |
| 6 | `active` | boolean | · |  | true |
| 7 | `created_at` | timestamptz | ✓ |  | now() |
| 8 | `updated_at` | timestamptz | ✓ |  | now() |

#### `sonic.email_designs`

Rows: **0** · Total: 32.0 KB (table 0 B, indexes 24.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.email_designs_id_seq':… |
| 2 | `email_id` | varchar(255) | · |  |  |
| 3 | `version` | integer | · |  |  |
| 4 | `parent_version_id` | integer | ✓ |  |  |
| 5 | `org_id` | integer | · |  |  |
| 6 | `workspace_id` | integer | · |  |  |
| 7 | `chat_id` | varchar(255) | · |  |  |
| 8 | `message_id` | integer | ✓ |  |  |
| 9 | `created_by` | integer | ✓ |  |  |
| 10 | `brief` | jsonb | ✓ |  |  |
| 11 | `block_doc` | jsonb | · |  |  |
| 12 | `patch` | jsonb | ✓ |  |  |
| 13 | `compiled_html_artifact_id` | integer | ✓ |  |  |
| 14 | `preview_png_artifact_id` | integer | ✓ |  |  |
| 15 | `vision_score` | jsonb | ✓ |  |  |
| 16 | `caniemail_report` | jsonb | ✓ |  |  |
| 17 | `brand_snapshot` | jsonb | ✓ |  |  |
| 18 | `status` | varchar(20) | ✓ |  |  |
| 19 | `active` | boolean | · |  | true |
| 20 | `created_at` | timestamptz | ✓ |  | now() |
| 21 | `updated_at` | timestamptz | ✓ |  | now() |

#### `sonic.email_logs`

Rows: **158** · Total: 96.0 KB (table 48.0 KB, indexes 16.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.email_logs_id_seq'::re… |
| 2 | `external_id` | varchar(255) | ✓ |  |  |
| 3 | `email_template_id` | integer | · |  |  |
| 4 | `to_emails` | jsonb | ✓ |  |  |
| 5 | `to_user_ids` | jsonb | ✓ |  |  |
| 6 | `subject` | varchar(255) | ✓ |  |  |
| 7 | `sent_at` | timestamptz | ✓ |  |  |
| 8 | `data` | jsonb | ✓ |  |  |
| 9 | `created_at` | timestamptz | · |  | now() |
| 10 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.email_templates`

Rows: **3** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.email_templates_id_seq… |
| 2 | `template_id` | integer | ✓ |  |  |
| 3 | `name` | varchar(50) | · |  |  |
| 4 | `subject` | varchar(255) | ✓ |  |  |
| 5 | `type` | varchar(50) | · |  |  |
| 6 | `body` | text | ✓ |  |  |
| 7 | `from_email` | varchar(255) | ✓ |  |  |
| 8 | `active` | boolean | · |  | true |
| 9 | `created_at` | timestamptz | · |  | now() |
| 10 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.embedding`

Rows: **3,415** · Total: 29.5 MB (table 2.5 MB, indexes 0 B, toast 27.0 MB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | ✓ |  |  |
| 2 | `resource_id` | integer | ✓ |  |  |
| 3 | `chunk` | text | ✓ |  |  |
| 4 | `embedding` | vector | ✓ |  |  |
| 5 | `created_at` | timestamptz | ✓ |  |  |
| 6 | `updated_at` | timestamptz | ✓ |  |  |

#### `sonic.error`

Rows: **2,556** · Total: 307 MB (table 3.0 MB, indexes 72.0 KB, toast 304 MB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.error_id_seq'::regclass) |
| 2 | `api` | varchar(255) | ✓ |  |  |
| 3 | `function` | varchar(50) | ✓ |  |  |
| 4 | `message` | text | ✓ |  |  |
| 5 | `type` | varchar(50) | ✓ |  |  |
| 6 | `user_id` | integer | ✓ |  |  |
| 7 | `data` | jsonb | ✓ |  |  |
| 8 | `trace` | text | ✓ |  |  |
| 9 | `stack` | text | ✓ |  |  |
| 10 | `error` | jsonb | ✓ |  |  |
| 11 | `col1` | text | ✓ |  |  |
| 12 | `col2` | text | ✓ |  |  |
| 13 | `col3` | text | ✓ |  |  |
| 14 | `created_at` | timestamptz | · |  | now() |
| 15 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.errors`

Rows: **0** · Total: 16.0 KB (table 0 B, indexes 8.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.errors_id_seq'::regclass) |
| 2 | `api` | varchar(255) | ✓ |  |  |
| 3 | `function` | varchar(50) | ✓ |  |  |
| 4 | `trace` | text | ✓ |  |  |
| 5 | `stack` | text | ✓ |  |  |
| 6 | `error` | jsonb | ✓ |  |  |
| 7 | `col1` | text | ✓ |  |  |
| 8 | `col2` | text | ✓ |  |  |
| 9 | `col3` | text | ✓ |  |  |
| 10 | `created_at` | timestamptz | · |  | now() |
| 11 | `updated_at` | timestamptz | · |  | now() |
| 12 | `type` | varchar(50) | ✓ |  |  |
| 13 | `message` | varchar(1000) | ✓ |  |  |

#### `sonic.eval_questions`

Rows: **0** · Total: 32.0 KB (table 0 B, indexes 24.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.eval_questions_id_seq'… |
| 2 | `eval_set_id` | integer | · |  |  |
| 3 | `source_conversation_id` | varchar(255) | ✓ |  |  |
| 4 | `question` | text | · |  |  |
| 5 | `category` | varchar(50) | · |  |  |
| 6 | `difficulty` | varchar(20) | · |  |  |
| 7 | `reference_answer` | text | · |  |  |
| 8 | `original_turn_count` | integer | ✓ |  |  |
| 9 | `is_multi_turn` | boolean | · |  | false |
| 10 | `approved` | boolean | · |  | false |
| 11 | `edited_question` | text | ✓ |  |  |
| 12 | `edited_reference_answer` | text | ✓ |  |  |
| 13 | `metadata` | jsonb | ✓ |  | '{}'::jsonb |
| 14 | `created_at` | timestamptz | · |  | now() |
| 15 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.eval_run_results`

Rows: **0** · Total: 48.0 KB (table 0 B, indexes 40.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.eval_run_results_id_se… |
| 2 | `eval_run_id` | integer | · |  |  |
| 3 | `eval_question_id` | integer | · |  |  |
| 4 | `config_id` | varchar(50) | · |  |  |
| 5 | `model` | varchar(100) | · |  |  |
| 6 | `reasoning_effort` | varchar(20) | · |  |  |
| 7 | `status` | varchar(20) | · |  | 'pending'::character varying |
| 8 | `client_ttft_ms` | integer | ✓ |  |  |
| 9 | `client_total_ms` | integer | ✓ |  |  |
| 10 | `response_text` | text | ✓ |  |  |
| 11 | `first_chunk_content` | varchar(255) | ✓ |  |  |
| 12 | `tools_called` | jsonb | ✓ |  | '[]'::jsonb |
| 13 | `token_usage` | jsonb | ✓ |  |  |
| 14 | `estimated_cost` | jsonb | ✓ |  |  |
| 15 | `quality_scores` | jsonb | ✓ |  |  |
| 16 | `error` | text | ✓ |  |  |
| 17 | `created_at` | timestamptz | · |  | now() |
| 18 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.eval_runs`

Rows: **0** · Total: 32.0 KB (table 0 B, indexes 24.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.eval_runs_id_seq'::reg… |
| 2 | `eval_set_id` | integer | · |  |  |
| 3 | `name` | varchar(255) | ✓ |  |  |
| 4 | `status` | varchar(20) | · |  | 'pending'::character varying |
| 5 | `configs` | jsonb | · |  |  |
| 6 | `total_questions` | integer | · |  | 0 |
| 7 | `total_configs` | integer | · |  | 0 |
| 8 | `completed_count` | integer | · |  | 0 |
| 9 | `api_url` | varchar(500) | ✓ |  |  |
| 10 | `org_id` | integer | ✓ |  |  |
| 11 | `workspace_id` | integer | ✓ |  |  |
| 12 | `started_at` | timestamptz | ✓ |  |  |
| 13 | `completed_at` | timestamptz | ✓ |  |  |
| 14 | `duration_ms` | integer | ✓ |  |  |
| 15 | `created_by` | integer | ✓ |  |  |
| 16 | `created_at` | timestamptz | · |  | now() |
| 17 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.eval_sets`

Rows: **0** · Total: 16.0 KB (table 0 B, indexes 8.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.eval_sets_id_seq'::reg… |
| 2 | `name` | varchar(255) | · |  |  |
| 3 | `source_file_name` | varchar(500) | ✓ |  |  |
| 4 | `source_conversation_count` | integer | ✓ |  |  |
| 5 | `status` | varchar(20) | · |  | 'draft'::character varying |
| 6 | `question_count` | integer | · |  | 0 |
| 7 | `metadata` | jsonb | ✓ |  | '{}'::jsonb |
| 8 | `created_by` | integer | ✓ |  |  |
| 9 | `created_at` | timestamptz | · |  | now() |
| 10 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.fathom_webhook_logs`

Rows: **0** · Total: 40.0 KB (table 0 B, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.fathom_webhook_logs_id… |
| 2 | `request_method` | varchar(10) | · |  |  |
| 3 | `request_path` | text | · |  |  |
| 4 | `request_url` | text | · |  |  |
| 5 | `webhook_id` | varchar(255) | ✓ |  |  |
| 6 | `webhook_timestamp` | varchar(100) | ✓ |  |  |
| 7 | `meeting_id` | varchar(255) | ✓ |  |  |
| 8 | `headers` | jsonb | · |  | '{}'::jsonb |
| 9 | `raw_body` | text | ✓ |  |  |
| 10 | `payload` | jsonb | ✓ |  |  |
| 11 | `verification_status` | varchar(20) | · |  | 'pending'::character varying |
| 12 | `processing_status` | varchar(30) | · |  | 'received'::character varying |
| 13 | `was_processed` | boolean | · |  | false |
| 14 | `response_status` | integer | ✓ |  |  |
| 15 | `result_message` | text | ✓ |  |  |
| 16 | `failure_reason` | text | ✓ |  |  |
| 17 | `sync_results` | jsonb | ✓ |  |  |
| 18 | `created_at` | timestamptz | · |  | now() |
| 19 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.file_chunks`

Rows: **72,951** · Total: 1.1 GB (table 148 MB, indexes 330 MB, toast 615 MB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.file_chunks_id_seq'::r… |
| 2 | `file_id` | integer | · |  |  |
| 3 | `file_type` | varchar(30) | · |  | 'file'::character varying |
| 4 | `org_id` | integer | · |  |  |
| 5 | `workspace_id` | integer | · |  |  |
| 6 | `chunk_index` | integer | · |  |  |
| 7 | `chunk_text` | text | · |  |  |
| 8 | `embedding` | vector | · |  |  |
| 9 | `token_count` | integer | ✓ |  |  |
| 10 | `metadata` | jsonb | ✓ |  |  |
| 11 | `created_at` | timestamptz | ✓ |  | now() |

#### `sonic.files`

Rows: **2,566** · Total: 3.4 MB (table 2.8 MB, indexes 552 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.files_id_seq'::regclass) |
| 2 | `workspace_id` | integer | · |  |  |
| 3 | `file_name` | varchar(255) | · |  |  |
| 4 | `original_name` | varchar(255) | · |  |  |
| 5 | `s3_key` | varchar(500) | · |  |  |
| 6 | `s3_url` | text | · |  |  |
| 7 | `public_url` | text | · |  |  |
| 8 | `signed_url` | text | ✓ |  |  |
| 9 | `signed_url_expiry` | timestamptz | ✓ |  |  |
| 10 | `mime_type` | varchar(100) | · |  |  |
| 11 | `file_size` | integer | · |  |  |
| 12 | `uploaded_by` | integer | · |  |  |
| 13 | `active` | boolean | · |  | true |
| 14 | `created_at` | timestamptz | ✓ |  | now() |
| 15 | `updated_at` | timestamptz | ✓ |  | now() |
| 16 | `project_id` | integer | ✓ |  |  |
| 17 | `chat_id` | varchar(255) | ✓ |  |  |
| 18 | `vector_store_id` | varchar(255) | ✓ |  |  |
| 19 | `vector_status` | varchar(50) | · |  | 'pending'::character varying |

#### `sonic.friction_incidents`

Rows: **890** · Total: 1.2 MB (table 1.0 MB, indexes 160 KB, toast 48.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.friction_incidents_id_… |
| 2 | `report_id` | integer | · |  |  |
| 3 | `chat_id` | varchar(255) | · |  |  |
| 4 | `org_id` | integer | · |  |  |
| 5 | `workspace_id` | integer | · |  |  |
| 6 | `agent_id` | integer | · |  |  |
| 7 | `user_id` | integer | · |  |  |
| 8 | `friction_category` | varchar(50) | · |  |  |
| 9 | `severity` | varchar(10) | · |  |  |
| 10 | `title` | varchar(500) | · |  |  |
| 11 | `explanation` | text | · |  |  |
| 12 | `cited_message_ids` | jsonb | · |  |  |
| 13 | `cited_snippets` | jsonb | · |  |  |
| 14 | `remedy` | text | · |  |  |
| 15 | `heuristic_signals` | jsonb | ✓ |  | '{}'::jsonb |
| 16 | `llm_confidence` | integer | ✓ |  |  |
| 17 | `metadata` | jsonb | ✓ |  | '{}'::jsonb |
| 18 | `created_at` | timestamptz | · |  | now() |
| 19 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.friction_reports`

Rows: **90** · Total: 104 KB (table 16.0 KB, indexes 48.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.friction_reports_id_se… |
| 2 | `status` | varchar(20) | · |  | 'pending'::character varying |
| 3 | `trigger_type` | varchar(20) | · |  |  |
| 4 | `period_start` | timestamptz | · |  |  |
| 5 | `period_end` | timestamptz | · |  |  |
| 6 | `total_conversations_scanned` | integer | · |  | 0 |
| 7 | `total_candidates_analyzed` | integer | · |  | 0 |
| 8 | `total_incidents_found` | integer | · |  | 0 |
| 9 | `total_analysis_failed` | integer | · |  | 0 |
| 10 | `duration_ms` | integer | ✓ |  |  |
| 11 | `error` | text | ✓ |  |  |
| 12 | `metadata` | jsonb | ✓ |  | '{}'::jsonb |
| 13 | `created_at` | timestamptz | · |  | now() |
| 14 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.invited_user`

Rows: **67** · Total: 40.0 KB (table 8.0 KB, indexes 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.invited_user_id_seq'::… |
| 2 | `email` | varchar(50) | · |  |  |
| 3 | `name` | varchar(50) | ✓ |  |  |
| 4 | `org_id` | integer | · |  |  |
| 5 | `workspace_id` | integer | · |  |  |
| 6 | `role` | varchar(50) | · |  |  |
| 7 | `invited_by` | integer | · |  |  |
| 8 | `accepted_at` | timestamptz | ✓ |  |  |
| 9 | `created_at` | timestamptz | · |  | now() |
| 10 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.invoice`

Rows: **0** · Total: 16.0 KB (table 0 B, indexes 8.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.invoice_id_seq'::regcl… |
| 2 | `org_id` | integer | ✓ |  |  |
| 3 | `hubspot_deal_id` | varchar(255) | ✓ |  |  |
| 4 | `stripe_user_id` | varchar(255) | · |  |  |
| 5 | `invoice_id` | varchar(255) | · |  |  |
| 6 | `invoice_pdf_url` | varchar(255) | · |  |  |
| 7 | `invoice_hosted_url` | varchar(255) | · |  |  |
| 8 | `invoice_status` | varchar(255) | · |  |  |
| 9 | `invoice_amount` | integer | · |  |  |
| 10 | `invoice_currency` | varchar(255) | · |  |  |
| 11 | `invoice_date` | timestamptz | · |  |  |
| 12 | `invoice_due_date` | timestamptz | · |  |  |
| 13 | `invoice_paid` | boolean | · |  |  |
| 14 | `created_at` | timestamptz | · |  | now() |
| 15 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.learning_conflicts`

Rows: **21** · Total: 64.0 KB (table 8.0 KB, indexes 48.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.learning_conflicts_id_… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `new_learning_id` | integer | · |  |  |
| 4 | `existing_learning_id` | integer | · |  |  |
| 5 | `reason` | text | · |  | ''::text |
| 6 | `status` | varchar(20) | · |  | 'open'::character varying |
| 7 | `resolved_action` | varchar(20) | ✓ |  |  |
| 8 | `resolved_by` | integer | ✓ |  |  |
| 9 | `resolved_at` | timestamptz | ✓ |  |  |
| 10 | `created_at` | timestamptz | · |  | now() |
| 11 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.message_artifacts`

Rows: **5,260** · Total: 8.8 MB (table 7.1 MB, indexes 1.3 MB, toast 336 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.message_artifacts_id_s… |
| 2 | `message_id` | integer | · |  |  |
| 3 | `workspace_id` | integer | · |  |  |
| 4 | `chat_id` | varchar(255) | · |  |  |
| 5 | `source_type` | varchar(30) | · |  |  |
| 6 | `openai_container_id` | varchar(255) | ✓ |  |  |
| 7 | `openai_file_id` | varchar(255) | ✓ |  |  |
| 8 | `file_name` | varchar(255) | · |  |  |
| 9 | `original_name` | varchar(255) | · |  |  |
| 10 | `blob_path` | text | · |  |  |
| 11 | `blob_url` | text | · |  |  |
| 12 | `public_url` | text | · |  |  |
| 13 | `signed_url` | text | ✓ |  |  |
| 14 | `signed_url_expiry` | timestamptz | ✓ |  |  |
| 15 | `mime_type` | varchar(100) | · |  |  |
| 16 | `file_size` | integer | · |  |  |
| 17 | `active` | boolean | · |  | true |
| 18 | `created_at` | timestamptz | ✓ |  | now() |
| 19 | `updated_at` | timestamptz | ✓ |  | now() |
| 20 | `is_saved` | boolean | · |  | false |
| 21 | `quality_score` | real | ✓ |  |  |
| 22 | `quality_breakdown` | jsonb | ✓ |  |  |
| 23 | `design_bundle` | jsonb | ✓ |  |  |
| 24 | `iteration_of_id` | integer | ✓ |  |  |
| 25 | `iteration_version` | integer | · |  | 1 |
| 26 | `lineage_root_id` | integer | ✓ |  |  |
| 27 | `metadata` | jsonb | ✓ |  |  |

#### `sonic.message_ttft_metrics`

Rows: **8,608** · Total: 10.5 MB (table 8.3 MB, indexes 2.2 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('sonic.message_ttft_metrics_i… |
| 2 | `created_at` | timestamptz | · |  | now() |
| 3 | `request_id` | uuid | · |  |  |
| 4 | `chat_id` | varchar(255) | · |  |  |
| 5 | `message_id` | integer | · |  |  |
| 6 | `user_id` | integer | · |  |  |
| 7 | `org_id` | integer | · |  |  |
| 8 | `workspace_id` | integer | · |  |  |
| 9 | `project_id` | integer | ✓ |  |  |
| 10 | `agent_name` | text | · |  |  |
| 11 | `model` | text | · |  |  |
| 12 | `mode` | text | ✓ |  |  |
| 13 | `env` | text | ✓ |  |  |
| 14 | `pm2_instance` | text | ✓ |  |  |
| 15 | `service_commit` | text | ✓ |  |  |
| 16 | `worker_uptime_ms` | bigint | ✓ |  |  |
| 17 | `ttft_ms` | integer | · |  |  |
| 18 | `total_ms` | integer | · |  |  |
| 19 | `pre_llm_ms` | integer | · |  |  |
| 20 | `llm_probe_ms` | integer | ✓ |  |  |
| 21 | `stream_duration_ms` | integer | ✓ |  |  |
| 22 | `phase_idempotency_check_ms` | integer | ✓ |  |  |
| 23 | `phase_ensure_chat_ms` | integer | ✓ |  |  |
| 24 | `phase_history_load_ms` | integer | ✓ |  |  |
| 25 | `phase_prompt_parallel_fetch_ms` | integer | ✓ |  |  |
| 26 | `phase_prompt_skills_ms` | integer | ✓ |  |  |
| 27 | `phase_prompt_file_context_ms` | integer | ✓ |  |  |
| 28 | `phase_prompt_build_ms` | integer | ✓ |  |  |
| 29 | `phase_mcp_resolve_ms` | integer | ✓ |  |  |
| 30 | `phase_tool_resolve_ms` | integer | ✓ |  |  |
| 31 | `phase_message_compression_ms` | integer | ✓ |  |  |
| 32 | `hl_project_chats_lookup_ms` | integer | ✓ |  |  |
| 33 | `hl_artifact_context_ms` | integer | ✓ |  |  |
| 34 | `hl_conversation_history_ms` | integer | ✓ |  |  |
| 35 | `convctx_active_session_ms` | integer | ✓ |  |  |
| 36 | `convctx_recent_messages_ms` | integer | ✓ |  |  |
| 37 | `convctx_memory_ms` | integer | ✓ |  |  |
| 38 | `convctx_assemble_context_ms` | integer | ✓ |  |  |
| 39 | `convctx_retrieve_relevant_ms` | integer | ✓ |  |  |
| 40 | `convctx_path` | text | ✓ |  |  |
| 41 | `ppf_org_domain_ms` | integer | ✓ |  |  |
| 42 | `ppf_langfuse_ms` | integer | ✓ |  |  |
| 43 | `ppf_brand_ms` | integer | ✓ |  |  |
| 44 | `ppf_instructions_ms` | integer | ✓ |  |  |
| 45 | `ppf_memory_ms` | integer | ✓ |  |  |
| 46 | `ppf_tool_learnings_ms` | integer | ✓ |  |  |
| 47 | `elig_tools_checked` | integer | ✓ |  |  |
| 48 | `elig_cached_count` | integer | ✓ |  |  |
| 49 | `elig_total_ms` | integer | ✓ |  |  |
| 50 | `elig_ineligible_tools` | text[] | ✓ |  |  |
| 51 | `elig_per_tool` | jsonb | ✓ |  |  |
| 52 | `cache_langfuse_prompt_hits` | integer | ✓ |  |  |
| 53 | `cache_langfuse_prompt_misses` | integer | ✓ |  |  |
| 54 | `cache_eligibility_hits` | integer | ✓ |  |  |
| 55 | `cache_eligibility_misses` | integer | ✓ |  |  |
| 56 | `cache_mcp_tool_defs_hits` | integer | ✓ |  |  |
| 57 | `cache_mcp_tool_defs_misses` | integer | ✓ |  |  |
| 58 | `fallback_langfuse` | boolean | · |  | false |
| 59 | `fallback_memory` | boolean | · |  | false |
| 60 | `fallback_tool_learnings` | boolean | · |  | false |
| 61 | `fallback_mcp_stale` | boolean | · |  | false |
| 62 | `tool_count` | integer | · |  | 0 |
| 63 | `tool_errors` | integer | · |  | 0 |
| 64 | `tool_executions` | jsonb | ✓ |  |  |
| 65 | `llm_cache_read_tokens` | integer | ✓ |  |  |
| 66 | `llm_cache_write_tokens` | integer | ✓ |  |  |
| 67 | `llm_uncached_tokens` | integer | ✓ |  |  |
| 68 | `llm_total_input_tokens` | integer | ✓ |  |  |
| 69 | `llm_cache_hit_rate` | integer | ✓ |  |  |
| 70 | `llm_context_mgmt_edits` | text | ✓ |  |  |
| 71 | `stream_completed` | boolean | · |  |  |
| 72 | `user_stopped` | boolean | · |  | false |
| 73 | `phase_sandbox_rehydrate_ms` | integer | ✓ |  |  |

#### `sonic.messages`

Rows: **18,650** · Total: 274 MB (table 18.7 MB, indexes 20.2 MB, toast 235 MB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.messages_id_seq'::regc… |
| 2 | `message` | text | · |  |  |
| 3 | `chat_id` | varchar(255) | · |  |  |
| 4 | `user_id` | integer | · |  |  |
| 5 | `masked_message` | text | · |  |  |
| 6 | `reasoning` | text | ✓ |  |  |
| 7 | `source` | text | · |  |  |
| 8 | `tool_call_type` | text | ✓ |  |  |
| 9 | `agent_id` | integer | ✓ |  | 3 |
| 10 | `tool_call_data` | jsonb | ✓ |  |  |
| 11 | `query` | text | ✓ |  |  |
| 12 | `reaction` | varchar(10) | ✓ |  |  |
| 13 | `created_at` | timestamptz | ✓ |  | now() |
| 14 | `updated_at` | timestamptz | ✓ |  | now() |
| 15 | `active` | boolean | · |  | true |
| 16 | `status` | varchar(20) | · |  | 'completed'::character varying |
| 17 | `client_message_id` | varchar(128) | ✓ |  |  |
| 18 | `session_id` | uuid | ✓ |  |  |
| 19 | `token_usage` | jsonb | ✓ |  |  |
| 20 | `error` | text | ✓ |  |  |
| 21 | `metadata` | jsonb | ✓ |  |  |
| 22 | `mode` | varchar(20) | ✓ |  |  |
| 23 | `search_tsv` | tsvector | ✓ |  |  |

#### `sonic.metering`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.metering_id_seq'::regc… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `meter` | jsonb | ✓ |  |  |
| 4 | `active` | boolean | · |  | true |
| 5 | `created_at` | timestamptz | · |  | now() |
| 6 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.notification`

Rows: **162** · Total: 200 KB (table 72.0 KB, indexes 88.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.notification_id_seq'::… |
| 2 | `event_key` | varchar(100) | · |  |  |
| 3 | `org_id` | integer | · |  |  |
| 4 | `workspace_id` | integer | ✓ |  |  |
| 5 | `recipient_user_id` | integer | ✓ |  |  |
| 6 | `actor_user_id` | integer | ✓ |  |  |
| 7 | `scope` | varchar(20) | · |  |  |
| 8 | `title` | varchar(255) | · |  |  |
| 9 | `body` | text | ✓ |  |  |
| 10 | `payload` | jsonb | ✓ |  | '{}'::jsonb |
| 11 | `severity` | varchar(20) | · |  | 'info'::character varying |
| 12 | `dedup_key` | varchar(255) | · |  |  |
| 13 | `read_at` | timestamptz | ✓ |  |  |
| 14 | `created_at` | timestamptz | · |  | now() |
| 15 | `recipient_email` | varchar(255) | ✓ |  |  |
| 16 | `is_archived` | boolean | · |  | false |

#### `sonic.notification_delivery`

Rows: **162** · Total: 112 KB (table 24.0 KB, indexes 48.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.notification_delivery_… |
| 2 | `notification_id` | integer | · |  |  |
| 3 | `channel` | varchar(20) | · |  |  |
| 4 | `status` | varchar(20) | · |  | 'pending'::character varying |
| 5 | `attempts` | integer | · |  | 0 |
| 6 | `last_attempt_at` | timestamptz | ✓ |  |  |
| 7 | `last_error` | text | ✓ |  |  |
| 8 | `external_id` | varchar(255) | ✓ |  |  |
| 9 | `created_at` | timestamptz | · |  | now() |
| 10 | `delivered_at` | timestamptz | ✓ |  |  |

#### `sonic.notification_event_type`

Rows: **10** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.notification_event_typ… |
| 2 | `event_key` | varchar(100) | · |  |  |
| 3 | `display_category` | varchar(50) | ✓ |  |  |
| 4 | `channels` | text[] | · |  |  |
| 5 | `email_template_id` | integer | ✓ |  |  |
| 6 | `title_template` | varchar(255) | · |  |  |
| 7 | `body_template` | text | ✓ |  |  |
| 8 | `severity` | varchar(20) | · |  | 'info'::character varying |
| 9 | `active` | boolean | · |  | true |
| 10 | `created_at` | timestamptz | · |  | now() |
| 11 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.org_report_results`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.org_report_results_id_… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `report_id` | integer | · |  |  |
| 4 | `result` | jsonb | ✓ |  |  |
| 5 | `generated_at` | timestamptz | · |  | now() |
| 6 | `created_at` | timestamptz | · |  | now() |
| 7 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.organisation`

Rows: **15** · Total: 200 KB (table 96.0 KB, indexes 64.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.organisation_id_seq'::… |
| 2 | `domain` | varchar | · |  |  |
| 3 | `name` | varchar | · |  |  |
| 4 | `website_url` | varchar(255) | ✓ |  |  |
| 5 | `settings` | jsonb | ✓ |  | '{"features": {"conan": {"hide": true… |
| 6 | `active` | boolean | · |  | true |
| 7 | `created_at` | timestamptz | ✓ |  | CURRENT_TIMESTAMP |
| 8 | `updated_at` | timestamptz | ✓ |  | CURRENT_TIMESTAMP |
| 9 | `category` | text | ✓ |  |  |
| 10 | `business_model` | text | ✓ |  |  |
| 11 | `org_favicon` | text | ✓ |  |  |
| 12 | `real_domain` | varchar | ✓ |  |  |
| 13 | `category_id` | integer | ✓ |  |  |

#### `sonic.payment_audit_logs`

Rows: **153** · Total: 568 KB (table 128 KB, indexes 48.0 KB, toast 392 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.payment_audit_logs_id_… |
| 2 | `event_id` | varchar(50) | · |  |  |
| 3 | `event` | varchar(50) | · |  |  |
| 4 | `object` | varchar(50) | · |  |  |
| 5 | `org_id` | integer | ✓ |  |  |
| 6 | `workspace_id` | integer | ✓ |  |  |
| 7 | `payment_product_id` | integer | ✓ |  |  |
| 8 | `payment_plan_id` | integer | ✓ |  |  |
| 9 | `email` | varchar(255) | ✓ |  |  |
| 10 | `unit_amount` | integer | ✓ |  |  |
| 11 | `currency` | varchar(10) | ✓ |  |  |
| 12 | `body` | jsonb | ✓ |  |  |
| 13 | `created_at` | timestamptz | · |  | now() |
| 14 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.payment_plans`

Rows: **7** · Total: 40.0 KB (table 8.0 KB, indexes 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.payment_plans_id_seq':… |
| 2 | `payment_product_id` | integer | · |  |  |
| 3 | `stripe_price_id` | varchar(50) | ✓ |  |  |
| 4 | `type` | varchar(50) | · |  |  |
| 5 | `package_type` | varchar(50) | · |  | 'paid'::character varying |
| 6 | `amount` | integer | · |  | 0 |
| 7 | `currency` | varchar(10) | · |  | 'USD'::character varying |
| 8 | `interval` | varchar(50) | · |  |  |
| 9 | `interval_count` | integer | · |  |  |
| 10 | `active` | boolean | · |  | true |
| 11 | `created_at` | timestamptz | · |  | now() |
| 12 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.payment_products`

Rows: **3** · Total: 64.0 KB (table 8.0 KB, indexes 48.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.payment_products_id_se… |
| 2 | `stripe_product_id` | varchar(50) | ✓ |  |  |
| 3 | `name` | varchar(50) | · |  |  |
| 4 | `description` | text | ✓ |  |  |
| 5 | `metadata` | jsonb | ✓ |  |  |
| 6 | `meter` | jsonb | ✓ |  |  |
| 7 | `active` | boolean | · |  | true |
| 8 | `created_at` | timestamptz | · |  | now() |
| 9 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.payment_sessions`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.payment_sessions_id_se… |
| 2 | `session_id` | varchar(150) | · |  |  |
| 3 | `org_id` | integer | · |  |  |
| 4 | `workspace_id` | integer | · |  |  |
| 5 | `payment_product_id` | integer | · |  |  |
| 6 | `payment_plan_id` | integer | · |  |  |
| 7 | `created_by` | integer | · |  |  |
| 8 | `unit_amount` | integer | ✓ |  |  |
| 9 | `currency` | varchar(10) | ✓ |  |  |
| 10 | `status` | varchar(50) | · |  |  |
| 11 | `payment_status` | varchar(50) | ✓ |  |  |
| 12 | `body` | jsonb | ✓ |  |  |
| 13 | `created_at` | timestamptz | · |  | now() |
| 14 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.projects`

Rows: **50** · Total: 64.0 KB (table 8.0 KB, indexes 48.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.campaigns_id_seq'::reg… |
| 2 | `name` | varchar(255) | · |  |  |
| 3 | `instructions` | text | ✓ |  |  |
| 4 | `workspace_id` | integer | · |  |  |
| 5 | `created_by` | integer | · |  |  |
| 6 | `updated_by` | integer | · |  |  |
| 7 | `active` | boolean | · |  | true |
| 8 | `status` | varchar(20) | · |  | 'Active'::character varying |
| 9 | `created_at` | timestamptz | · |  | now() |
| 10 | `updated_at` | timestamptz | · |  | now() |
| 11 | `description` | text | ✓ |  |  |
| 12 | `metadata` | jsonb | ✓ |  | '{}'::jsonb |
| 13 | `is_default` | boolean | · |  | false |
| 14 | `is_starred` | boolean | · |  | false |

#### `sonic.queries`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.queries_id_seq'::regcl… |
| 2 | `report_id` | integer | · |  |  |
| 3 | `query` | text | · |  |  |
| 4 | `created_by` | integer | · |  | 0 |
| 5 | `updated_by` | integer | · |  | 0 |
| 6 | `result` | jsonb | ✓ |  |  |
| 7 | `result_generated_at` | timestamptz | ✓ |  |  |
| 8 | `active` | boolean | · |  | true |
| 9 | `created_at` | timestamptz | · |  | now() |
| 10 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.reports`

Rows: **5** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.reports_id_seq'::regcl… |
| 2 | `name` | varchar(50) | · |  |  |
| 3 | `type` | varchar(50) | · |  |  |
| 4 | `query` | jsonb | ✓ |  |  |
| 5 | `active` | boolean | · |  | true |
| 6 | `created_at` | timestamptz | · |  | now() |
| 7 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.reports_org`

Rows: **0** · Total: 64.0 KB (table 8.0 KB, indexes 16.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.reports_org_id_seq'::r… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `report_id` | integer | · |  |  |
| 4 | `variables` | jsonb | ✓ |  |  |
| 5 | `active` | boolean | · |  | true |
| 6 | `created_at` | timestamptz | ✓ |  | now() |
| 7 | `updated_at` | timestamptz | ✓ |  | now() |

#### `sonic.resource`

Rows: **1,944** · Total: 264 KB (table 256 KB, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | ✓ |  |  |
| 2 | `location` | text | ✓ |  |  |
| 3 | `agent_id` | integer | ✓ |  |  |
| 4 | `created_at` | timestamptz | ✓ |  |  |
| 5 | `updated_at` | timestamptz | ✓ |  |  |

#### `sonic.rule_set`

Rows: **3** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.rule_set_id_seq'::regc… |
| 2 | `name` | varchar(50) | · |  |  |
| 3 | `rules` | jsonb | · |  |  |
| 4 | `active` | boolean | · |  | true |
| 5 | `created_at` | timestamptz | · |  | now() |
| 6 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.screens`

Rows: **0** · Total: 16.0 KB (table 0 B, indexes 8.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `screen_id` | text | · | PK |  |
| 2 | `screen_name` | text | ✓ |  |  |
| 3 | `app_id` | uuid | · |  |  |
| 4 | `app_package_name` | text | ✓ |  |  |
| 5 | `app_version` | text | ✓ |  |  |
| 6 | `actions` | jsonb | ✓ |  | '[]'::jsonb |
| 7 | `incomings` | jsonb | ✓ |  | '[]'::jsonb |
| 8 | `outgoings` | jsonb | ✓ |  | '[]'::jsonb |
| 9 | `inputs` | jsonb | ✓ |  | '[]'::jsonb |
| 10 | `screenshot_path` | text | ✓ |  |  |
| 11 | `actions_count` | integer | ✓ |  |  |
| 12 | `inputs_count` | integer | ✓ |  |  |
| 13 | `indegree` | integer | ✓ |  |  |
| 14 | `outdegree` | integer | ✓ |  |  |
| 15 | `created_at` | timestamptz | ✓ |  | now() |
| 16 | `updated_at` | timestamptz | ✓ |  | now() |

#### `sonic.skills`

Rows: **1** · Total: 144 KB (table 8.0 KB, indexes 80.0 KB, toast 56.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.skills_id_seq'::regclass) |
| 2 | `workspace_id` | integer | ✓ |  |  |
| 3 | `name` | varchar(255) | · |  |  |
| 4 | `description` | text | ✓ |  |  |
| 6 | `body` | text | · |  |  |
| 8 | `is_active` | boolean | · |  | true |
| 9 | `suggested_by` | varchar(20) | ✓ |  | 'user'::character varying |
| 10 | `approval_status` | varchar(20) | · |  | 'approved'::character varying |
| 11 | `created_by` | integer | · |  |  |
| 12 | `updated_by` | integer | · |  |  |
| 13 | `created_at` | timestamptz | ✓ |  | now() |
| 14 | `updated_at` | timestamptz | ✓ |  | now() |
| 15 | `scope` | varchar(20) | · |  | 'workspace'::character varying |
| 16 | `agent_scope` | text[] | · |  | '{}'::text[] |

#### `sonic.slack_connection`

Rows: **13** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.slack_connection_id_se… |
| 2 | `channel_id` | varchar(50) | · |  |  |
| 3 | `channel_name` | varchar(80) | · |  |  |
| 4 | `org_id` | integer | · |  |  |
| 5 | `workspace_id` | integer | · |  |  |
| 6 | `created_by` | integer | · |  |  |
| 7 | `invited_email` | varchar(255) | ✓ |  |  |
| 8 | `created_at` | timestamptz | · |  | now() |
| 9 | `updated_at` | timestamptz | · |  | now() |
| 10 | `blob_folder_name` | varchar(150) | ✓ |  |  |
| 11 | `description` | text | ✓ |  |  |
| 12 | `is_ext_shared` | boolean | · |  | false |
| 13 | `active` | boolean | · |  | true |
| 14 | `backfill` | boolean | · |  | false |
| 15 | `slack_team_id` | varchar(50) | ✓ |  |  |

#### `sonic.slack_messages`

Rows: **923** · Total: 624 KB (table 496 KB, indexes 96.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.slack_messages_id_seq'… |
| 2 | `date` | date | · |  |  |
| 3 | `org_id` | integer | · |  |  |
| 4 | `channel_id` | varchar(255) | · |  |  |
| 5 | `context_type` | varchar(50) | · |  | 'slack'::character varying |
| 6 | `blob_path` | text | · |  |  |
| 7 | `blob_public_url` | text | · |  |  |
| 8 | `vector_store_id` | varchar(255) | ✓ |  |  |
| 9 | `vector_store_file_id` | varchar(255) | ✓ |  |  |
| 10 | `created_at` | timestamptz | · |  | now() |
| 11 | `updated_at` | timestamptz | · |  | now() |
| 12 | `vector_store_status` | varchar(50) | ✓ |  |  |

#### `sonic.slack_metrics_reports`

Rows: **15** · Total: 128 KB (table 72.0 KB, indexes 16.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.slack_metrics_reports_… |
| 2 | `metrics` | varchar(255) | · |  |  |
| 3 | `definition` | text | ✓ |  |  |
| 4 | `calculate` | text | ✓ |  |  |
| 5 | `query` | text | ✓ |  |  |
| 6 | `result` | jsonb | ✓ |  |  |
| 7 | `timestamp` | timestamptz | ✓ |  | now() |
| 8 | `slack_client_id` | integer | · |  |  |

#### `sonic.slack_user_installs`

Rows: **3** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.slack_user_installs_id… |
| 2 | `sonic_user_id` | integer | · |  |  |
| 3 | `slack_team_id` | varchar(50) | · |  |  |
| 4 | `slack_user_id` | varchar(50) | · |  |  |
| 5 | `user_token_ciphertext` | text | · |  |  |
| 6 | `key_version` | integer | · |  | 1 |
| 7 | `scopes` | text | ✓ |  |  |
| 8 | `status` | varchar(20) | · |  | 'active'::character varying |
| 9 | `installed_at` | timestamptz | · |  | now() |
| 10 | `last_validated_at` | timestamptz | ✓ |  |  |
| 11 | `slack_team_name` | text | ✓ |  |  |
| 12 | `user_name` | text | ✓ |  |  |
| 13 | `user_image` | text | ✓ |  |  |

#### `sonic.status_updates`

Rows: **0** · Total: 16.0 KB (table 0 B, indexes 8.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `org_id` | varchar(255) | · |  |  |
| 2 | `workspace_id` | varchar(255) | · |  |  |
| 3 | `process` | varchar(255) | · |  |  |
| 4 | `status` | varchar(20) | · |  |  |
| 5 | `updated_at` | timestamptz | ✓ |  | CURRENT_TIMESTAMP |

#### `sonic.streams`

Rows: **9,326** · Total: 2.0 MB (table 904 KB, indexes 1.1 MB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK |  |
| 2 | `chat_id` | varchar(255) | · |  |  |
| 3 | `created_at` | timestamptz | · |  | now() |

#### `sonic.stripe_user`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.stripe_user_id_seq'::r… |
| 2 | `user_id` | integer | ✓ |  |  |
| 3 | `stripe_user_id` | varchar(255) | · |  |  |
| 4 | `payment_method` | varchar(255) | ✓ |  |  |
| 5 | `payment_method_details` | jsonb | ✓ |  |  |
| 6 | `customer_email` | varchar(255) | ✓ |  |  |
| 7 | `customer_phone` | varchar(255) | ✓ |  |  |
| 8 | `customer_name` | varchar(255) | ✓ |  |  |
| 9 | `customer_address` | jsonb | ✓ |  |  |
| 10 | `created_at` | timestamptz | · |  | now() |
| 11 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.subscriptions`

Rows: **0** · Total: 16.0 KB (table 0 B, indexes 8.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.subscriptions_id_seq':… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `payment_product_id` | integer | · |  |  |
| 4 | `payment_plan_id` | integer | · |  |  |
| 5 | `stripe_subscription_id` | varchar(50) | · |  |  |
| 6 | `subscription_start_at` | timestamptz | · |  |  |
| 7 | `subscription_end_at` | timestamptz | · |  |  |
| 8 | `payment_gateway` | varchar(50) | · |  | 'stripe'::character varying |
| 9 | `created_by` | integer | · |  |  |
| 10 | `active` | boolean | · |  | true |
| 11 | `meter` | jsonb | ✓ |  |  |
| 12 | `created_at` | timestamptz | · |  | now() |
| 13 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.task_step_updates`

Rows: **2,940** · Total: 8.0 MB (table 960 KB, indexes 264 KB, toast 6.8 MB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `task_id` | uuid | · |  |  |
| 2 | `step_name` | text | · |  |  |
| 3 | `step_description` | text | ✓ |  |  |
| 4 | `step_status` | text | · |  |  |
| 5 | `step_timestamp` | timestamptz | · |  | now() |
| 6 | `metadata` | jsonb | ✓ |  |  |

#### `sonic.tasks`

Rows: **940** · Total: 296 KB (table 200 KB, indexes 56.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `task_id` | uuid | · | PK |  |
| 2 | `org_id` | integer | · |  |  |
| 3 | `workspace_id` | integer | · |  |  |
| 4 | `tool_id` | integer | ✓ |  |  |
| 5 | `task_name` | text | · |  |  |
| 6 | `task_description` | text | ✓ |  |  |
| 7 | `task_state` | text | · |  |  |
| 8 | `created_by` | text | · |  |  |
| 9 | `created_at` | timestamptz | ✓ |  | now() |
| 10 | `updated_at` | timestamptz | ✓ |  | now() |

#### `sonic.tool`

Rows: **7** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.tool_id_seq'::regclass) |
| 2 | `name` | varchar(50) | · |  |  |
| 3 | `type` | varchar(50) | · |  |  |
| 4 | `notes` | text | ✓ |  |  |
| 5 | `config` | jsonb | ✓ |  |  |
| 6 | `docs_url` | text | ✓ |  |  |
| 7 | `active` | boolean | · |  | true |
| 8 | `created_at` | timestamptz | · |  | now() |
| 9 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.tool_learnings`

Rows: **256** · Total: 4.4 MB (table 264 KB, indexes 2.1 MB, toast 2.1 MB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.tool_learnings_id_seq'… |
| 2 | `tool_name` | varchar(255) | · |  |  |
| 3 | `lesson_type` | varchar(30) | · |  |  |
| 4 | `lesson` | text | · |  |  |
| 5 | `context` | text | ✓ |  |  |
| 6 | `confidence` | integer | · |  | 40 |
| 7 | `embedding` | vector | · |  |  |
| 8 | `metadata` | jsonb | · |  | '{}'::jsonb |
| 9 | `is_active` | boolean | · |  | true |
| 10 | `created_at` | timestamptz | · |  | now() |
| 11 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.tool_result_archive`

Rows: **0** · Total: 40.0 KB (table 0 B, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.tool_result_archive_id… |
| 2 | `chat_id` | varchar(255) | · |  |  |
| 3 | `message_id` | integer | · |  |  |
| 4 | `tool_call_id` | varchar(128) | ✓ |  |  |
| 5 | `tool_name` | varchar(100) | · |  |  |
| 6 | `summary` | text | · |  |  |
| 7 | `summary_tokens` | integer | · |  |  |
| 8 | `full_result` | text | · |  |  |
| 9 | `full_result_tokens` | integer | · |  |  |
| 10 | `artifact_urls` | jsonb | ✓ |  | '[]'::jsonb |
| 11 | `embedding` | vector | ✓ |  |  |
| 12 | `created_at` | timestamptz | · |  | now() |

#### `sonic.transactions`

Rows: **0** · Total: 16.0 KB (table 0 B, indexes 8.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.transactions_id_seq'::… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `payment_product_id` | integer | · |  |  |
| 4 | `payment_plan_id` | integer | · |  |  |
| 5 | `stripe_id` | varchar(255) | ✓ |  |  |
| 6 | `payment_method_id` | varchar(255) | ✓ |  |  |
| 7 | `payment_method_type` | varchar(255) | ✓ |  |  |
| 8 | `payment_method_details` | jsonb | ✓ |  |  |
| 9 | `amount` | integer | · |  |  |
| 10 | `status` | varchar(50) | · |  |  |
| 11 | `invoice_id` | varchar(50) | ✓ |  |  |
| 12 | `invoice_hosted_url` | varchar(255) | ✓ |  |  |
| 13 | `invoice_pdf_url` | varchar(255) | ✓ |  |  |
| 14 | `receipt_url` | varchar(255) | ✓ |  |  |
| 15 | `currency` | varchar(10) | · |  |  |
| 16 | `created_at` | timestamptz | · |  | now() |

#### `sonic.user`

Rows: **16** · Total: 88.0 KB (table 16.0 KB, indexes 32.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.user_id_seq'::regclass) |
| 2 | `org_id` | integer | ✓ |  |  |
| 3 | `email` | varchar(255) | · |  |  |
| 4 | `name` | varchar(255) | · |  |  |
| 5 | `picture` | varchar(255) | ✓ |  |  |
| 6 | `phoneNumber` | varchar(50) | ✓ |  |  |
| 7 | `designation` | varchar(255) | ✓ |  |  |
| 8 | `hashed_password` | varchar(255) | ✓ |  |  |
| 10 | `created_at` | timestamptz | · |  | now() |
| 11 | `updated_at` | timestamptz | · |  | now() |
| 12 | `active` | boolean | · |  | true |

#### `sonic.user_login_data`

Rows: **16** · Total: 152 KB (table 24.0 KB, indexes 88.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.user_login_data_id_seq… |
| 2 | `user_id` | integer | · |  |  |
| 3 | `refresh_token` | text | ✓ |  |  |
| 4 | `expires_at` | timestamptz | ✓ |  |  |
| 5 | `password_attempts` | integer | · |  | 0 |
| 6 | `last_password_attempt_at` | timestamptz | ✓ |  |  |
| 7 | `last_logged_in_at` | timestamptz | · |  | now() |
| 8 | `verification_code_tries` | integer | · |  | 0 |
| 9 | `verification_code` | integer | ✓ |  |  |
| 10 | `verification_code_expires_at` | timestamptz | ✓ |  |  |
| 11 | `last_verification_code_sent_at` | timestamptz | ✓ |  |  |
| 12 | `last_password_reset_at` | timestamptz | ✓ |  |  |
| 13 | `created_at` | timestamptz | · |  | now() |
| 14 | `updated_at` | timestamptz | · |  | now() |
| 15 | `previous_refresh_token` | text | ✓ |  |  |
| 16 | `previous_refresh_token_valid_until` | timestamptz | ✓ |  |  |

#### `sonic.user_memories`

Rows: **1,960** · Total: 34.5 MB (table 848 KB, indexes 16.6 MB, toast 17.0 MB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.user_memories_id_seq':… |
| 2 | `user_id` | integer | · |  |  |
| 3 | `org_id` | integer | · |  |  |
| 4 | `workspace_id` | integer | · |  |  |
| 5 | `chat_id` | varchar(255) | ✓ |  |  |
| 6 | `source_message_id` | integer | ✓ |  |  |
| 7 | `memory_type` | varchar(20) | · |  |  |
| 8 | `content` | text | · |  |  |
| 9 | `confidence` | integer | · |  | 50 |
| 10 | `embedding` | vector | ✓ |  |  |
| 11 | `is_active` | boolean | · |  | true |
| 12 | `metadata` | jsonb | ✓ |  | '{}'::jsonb |
| 13 | `created_at` | timestamptz | · |  | now() |
| 14 | `updated_at` | timestamptz | · |  | now() |
| 15 | `scope` | varchar(20) | · |  | 'user'::character varying |
| 16 | `project_id` | integer | ✓ |  |  |
| 17 | `write_source` | varchar(20) | · |  | 'extractor'::character varying |

#### `sonic.user_organization`

Rows: **92** · Total: 80.0 KB (table 16.0 KB, indexes 32.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `user_id` | integer | · |  |  |
| 3 | `org_id` | integer | · |  |  |
| 4 | `is_active` | boolean | · |  | true |
| 5 | `created_at` | timestamptz | · |  | now() |
| 6 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.user_reported_issues`

Rows: **54** · Total: 200 KB (table 80.0 KB, indexes 80.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.user_reported_issues_i… |
| 2 | `chat_id` | varchar(255) | · |  |  |
| 3 | `org_id` | integer | · |  |  |
| 4 | `workspace_id` | integer | · |  |  |
| 5 | `user_id` | integer | · |  |  |
| 6 | `agent_id` | integer | · |  |  |
| 7 | `description` | text | · |  |  |
| 8 | `message_id` | integer | ✓ |  |  |
| 9 | `assistant_message_id` | integer | ✓ |  |  |
| 10 | `suggestions_text` | text | ✓ |  |  |
| 11 | `processed_by_report_id` | integer | ✓ |  |  |
| 12 | `metadata` | jsonb | ✓ |  | '{}'::jsonb |
| 13 | `created_at` | timestamptz | · |  | now() |
| 14 | `updated_at` | timestamptz | · |  | now() |
| 15 | `status` | varchar(20) | · |  | 'open'::character varying |
| 16 | `status_updated_at` | timestamptz | ✓ |  |  |
| 17 | `status_updated_by` | integer | ✓ |  |  |

#### `sonic.user_roles`

Rows: **92** · Total: 96.0 KB (table 16.0 KB, indexes 48.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.user_roles_id_seq'::re… |
| 2 | `user_id` | integer | · |  |  |
| 3 | `org_id` | integer | · |  |  |
| 4 | `workspace_id` | integer | · |  |  |
| 5 | `role` | varchar(10) | · |  | 'admin'::character varying |
| 6 | `rule_set_id` | integer | ✓ |  |  |
| 7 | `created_by` | integer | · |  |  |
| 8 | `updated_by` | integer | · |  |  |
| 9 | `referred_by` | integer | ✓ |  |  |
| 10 | `created_at` | timestamptz | · |  | now() |
| 11 | `updated_at` | timestamptz | · |  | now() |

#### `sonic.workspace`

Rows: **15** · Total: 96.0 KB (table 8.0 KB, indexes 48.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('sonic.workspace_id_seq'::reg… |
| 2 | `org_id` | integer | · |  |  |
| 3 | `name` | varchar | · |  | 'Default Workspace'::character varying |
| 6 | `defaults` | jsonb | ✓ |  | '{"hourFormat": "24", "weekFormat": "… |
| 7 | `active` | boolean | · |  | true |
| 8 | `created_at` | timestamptz | ✓ |  | CURRENT_TIMESTAMP |
| 9 | `updated_at` | timestamptz | ✓ |  | CURRENT_TIMESTAMP |
| 10 | `vector_store_id` | varchar(255) | ✓ |  |  |
| 11 | `vectorstore_name` | varchar(255) | ✓ |  |  |

---

### `tryedencom`

*Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data)* — 36 tables · 39,951,361 rows · 139 GB

#### `tryedencom.customer_journey_web_runs`

Rows: **2** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `run_id` | text | · | PK |  |
| 2 | `run_type` | text | · | PK | 'post-onboarding'::text |
| 3 | `website_id` | uuid | · |  |  |
| 4 | `run_started_at` | timestamptz | ✓ |  | now() |
| 5 | `run_completed_at` | timestamptz | ✓ |  |  |
| 6 | `run_status` | text | · |  |  |
| 7 | `azure_blob_link` | text | ✓ |  |  |
| 8 | `agent_graph_blob_link` | text | ✓ |  |  |
| 9 | `phase_status` | text | ✓ |  | 'initiating'::text |
| 10 | `created_at` | timestamptz | ✓ |  | now() |
| 11 | `updated_at` | timestamptz | ✓ |  | now() |

#### `tryedencom.customer_journey_web_screens`

Rows: **115** · Total: 856 KB (table 160 KB, indexes 16.0 KB, toast 680 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `run_id` | text | · | PK |  |
| 2 | `run_type` | text | · | PK | 'post-onboarding'::text |
| 3 | `screen_id` | text | · | PK |  |
| 4 | `screen_name` | text | ✓ |  |  |
| 5 | `website_id` | uuid | · |  |  |
| 6 | `domain` | text | ✓ |  |  |
| 7 | `actions` | jsonb | ✓ |  | '[]'::jsonb |
| 8 | `incomings` | jsonb | ✓ |  | '[]'::jsonb |
| 9 | `outgoings` | jsonb | ✓ |  | '[]'::jsonb |
| 10 | `inputs` | jsonb | ✓ |  | '[]'::jsonb |
| 11 | `screenshot_path` | text | ✓ |  |  |
| 12 | `created_at` | timestamptz | ✓ |  | now() |
| 13 | `updated_at` | timestamptz | ✓ |  | now() |

#### `tryedencom.customer_journey_websites`

Rows: **1** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `website_id` | uuid | · | PK | gen_random_uuid() |
| 2 | `domain` | text | · |  |  |
| 3 | `org_id` | bigint | · |  |  |
| 4 | `website_url` | text | ✓ |  |  |
| 5 | `created_at` | timestamptz | ✓ |  | now() |
| 6 | `updated_at` | timestamptz | ✓ |  | now() |

#### `tryedencom.event_attributes`

Rows: **20,016** · Total: 9.3 MB (table 5.9 MB, indexes 3.3 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('tryedencom.event_attributes_… |
| 2 | `attribute_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  | 'manual'::text |
| 5 | `active` | boolean | · |  | true |
| 6 | `event_name` | text | · |  |  |
| 7 | `created_at` | timestamptz | · |  | CURRENT_TIMESTAMP |
| 8 | `updated_at` | timestamptz | · |  | CURRENT_TIMESTAMP |

#### `tryedencom.event_attributes_temp_bwwt`

Rows: **~0** · Total: 8.0 KB (table 0 B, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `attribute_name` | text | ✓ |  |  |
| 2 | `description` | text | ✓ |  |  |
| 3 | `source` | text | · |  |  |
| 4 | `active` | boolean | · |  |  |
| 5 | `event_name` | text | ✓ |  |  |
| 6 | `created_at` | timestamp | · |  |  |
| 7 | `updated_at` | timestamp | · |  |  |

#### `tryedencom.event_attributes_temp_cfoi`

Rows: **~0** · Total: 8.0 KB (table 0 B, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `attribute_name` | text | ✓ |  |  |
| 2 | `description` | text | ✓ |  |  |
| 3 | `source` | text | · |  |  |
| 4 | `active` | boolean | · |  |  |
| 5 | `event_name` | text | ✓ |  |  |
| 6 | `created_at` | timestamp | · |  |  |
| 7 | `updated_at` | timestamp | · |  |  |

#### `tryedencom.event_attributes_temp_djlc`

Rows: **~0** · Total: 8.0 KB (table 0 B, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `attribute_name` | text | ✓ |  |  |
| 2 | `description` | text | ✓ |  |  |
| 3 | `source` | text | · |  |  |
| 4 | `active` | boolean | · |  |  |
| 5 | `event_name` | text | ✓ |  |  |
| 6 | `created_at` | timestamp | · |  |  |
| 7 | `updated_at` | timestamp | · |  |  |

#### `tryedencom.event_attributes_temp_eeda`

Rows: **~0** · Total: 8.0 KB (table 0 B, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `attribute_name` | text | ✓ |  |  |
| 2 | `description` | text | ✓ |  |  |
| 3 | `source` | text | · |  |  |
| 4 | `active` | boolean | · |  |  |
| 5 | `event_name` | text | ✓ |  |  |
| 6 | `created_at` | timestamp | · |  |  |
| 7 | `updated_at` | timestamp | · |  |  |

#### `tryedencom.event_attributes_temp_fesq`

Rows: **~0** · Total: 8.0 KB (table 0 B, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `attribute_name` | text | ✓ |  |  |
| 2 | `description` | text | ✓ |  |  |
| 3 | `source` | text | · |  |  |
| 4 | `active` | boolean | · |  |  |
| 5 | `event_name` | text | ✓ |  |  |
| 6 | `created_at` | timestamp | · |  |  |
| 7 | `updated_at` | timestamp | · |  |  |

#### `tryedencom.event_attributes_temp_hgzd`

Rows: **~0** · Total: 8.0 KB (table 0 B, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `attribute_name` | text | ✓ |  |  |
| 2 | `description` | text | ✓ |  |  |
| 3 | `source` | text | · |  |  |
| 4 | `active` | boolean | · |  |  |
| 5 | `event_name` | text | ✓ |  |  |
| 6 | `created_at` | timestamp | · |  |  |
| 7 | `updated_at` | timestamp | · |  |  |

#### `tryedencom.event_attributes_temp_hnmm`

Rows: **~0** · Total: 8.0 KB (table 0 B, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `attribute_name` | text | ✓ |  |  |
| 2 | `description` | text | ✓ |  |  |
| 3 | `source` | text | · |  |  |
| 4 | `active` | boolean | · |  |  |
| 5 | `event_name` | text | ✓ |  |  |
| 6 | `created_at` | timestamp | · |  |  |
| 7 | `updated_at` | timestamp | · |  |  |

#### `tryedencom.event_attributes_temp_jwii`

Rows: **~0** · Total: 8.0 KB (table 0 B, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `attribute_name` | text | ✓ |  |  |
| 2 | `description` | text | ✓ |  |  |
| 3 | `source` | text | · |  |  |
| 4 | `active` | boolean | · |  |  |
| 5 | `event_name` | text | ✓ |  |  |
| 6 | `created_at` | timestamp | · |  |  |
| 7 | `updated_at` | timestamp | · |  |  |

#### `tryedencom.event_attributes_temp_lmgh`

Rows: **~0** · Total: 8.0 KB (table 0 B, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `attribute_name` | text | ✓ |  |  |
| 2 | `description` | text | ✓ |  |  |
| 3 | `source` | text | · |  |  |
| 4 | `active` | boolean | · |  |  |
| 5 | `event_name` | text | ✓ |  |  |
| 6 | `created_at` | timestamp | · |  |  |
| 7 | `updated_at` | timestamp | · |  |  |

#### `tryedencom.event_attributes_temp_netr`

Rows: **~0** · Total: 8.0 KB (table 0 B, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `attribute_name` | text | ✓ |  |  |
| 2 | `description` | text | ✓ |  |  |
| 3 | `source` | text | · |  |  |
| 4 | `active` | boolean | · |  |  |
| 5 | `event_name` | text | ✓ |  |  |
| 6 | `created_at` | timestamp | · |  |  |
| 7 | `updated_at` | timestamp | · |  |  |

#### `tryedencom.event_attributes_temp_omzs`

Rows: **~0** · Total: 8.0 KB (table 0 B, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `attribute_name` | text | ✓ |  |  |
| 2 | `description` | text | ✓ |  |  |
| 3 | `source` | text | · |  |  |
| 4 | `active` | boolean | · |  |  |
| 5 | `event_name` | text | ✓ |  |  |
| 6 | `created_at` | timestamp | · |  |  |
| 7 | `updated_at` | timestamp | · |  |  |

#### `tryedencom.event_attributes_temp_vpva`

Rows: **~0** · Total: 8.0 KB (table 0 B, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `attribute_name` | text | ✓ |  |  |
| 2 | `description` | text | ✓ |  |  |
| 3 | `source` | text | · |  |  |
| 4 | `active` | boolean | · |  |  |
| 5 | `event_name` | text | ✓ |  |  |
| 6 | `created_at` | timestamp | · |  |  |
| 7 | `updated_at` | timestamp | · |  |  |

#### `tryedencom.events_catalog`

Rows: **1,230** · Total: 784 KB (table 520 KB, indexes 224 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('tryedencom.events_catalog_id… |
| 2 | `event_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  | 'manual'::text |
| 5 | `active` | boolean | · |  | true |
| 6 | `created_at` | timestamptz | · |  | CURRENT_TIMESTAMP |
| 7 | `updated_at` | timestamptz | · |  | CURRENT_TIMESTAMP |

#### `tryedencom.mixpanel_events`

Rows: **~22,162,096** · Total: 112 GB (table 47.8 GB, indexes 7.9 GB, toast 56.7 GB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `event` | text | ✓ |  |  |
| 2 | `time` | bigint | ✓ |  |  |
| 3 | `distinct_id` | text | ✓ |  |  |
| 4 | `insert_id` | text | ✓ |  |  |
| 5 | `properties` | text | ✓ |  |  |
| 6 | `metadata` | text | ✓ |  |  |
| 7 | `created_at` | numeric(20,6) | ✓ |  |  |

#### `tryedencom.mixpanel_events_temp_iolc`

Rows: **~0** · Total: 8.0 KB (table 0 B, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `event` | text | ✓ |  |  |
| 2 | `time` | bigint | ✓ |  |  |
| 3 | `distinct_id` | text | ✓ |  |  |
| 4 | `insert_id` | text | ✓ |  |  |
| 5 | `properties` | text | ✓ |  |  |
| 6 | `metadata` | text | ✓ |  |  |
| 7 | `created_at` | double | ✓ |  |  |

#### `tryedencom.mixpanel_events_temp_iorc`

Rows: **~2,581,865** · Total: 5.9 GB (table 3.8 GB, indexes 0 B, toast 2.1 GB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `event` | text | ✓ |  |  |
| 2 | `time` | bigint | ✓ |  |  |
| 3 | `distinct_id` | text | ✓ |  |  |
| 4 | `insert_id` | text | ✓ |  |  |
| 5 | `properties` | text | ✓ |  |  |
| 6 | `metadata` | text | ✓ |  |  |
| 7 | `created_at` | double | ✓ |  |  |

#### `tryedencom.mixpanel_events_temp_lbci`

Rows: **~367,908** · Total: 3.8 GB (table 466 MB, indexes 0 B, toast 3.3 GB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `event` | text | ✓ |  |  |
| 2 | `time` | bigint | ✓ |  |  |
| 3 | `distinct_id` | text | ✓ |  |  |
| 4 | `insert_id` | text | ✓ |  |  |
| 5 | `properties` | text | ✓ |  |  |
| 6 | `metadata` | text | ✓ |  |  |
| 7 | `created_at` | double | ✓ |  |  |

#### `tryedencom.mixpanel_events_temp_lunr`

Rows: **~1,909,896** · Total: 4.5 GB (table 2.7 GB, indexes 0 B, toast 1.8 GB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `event` | text | ✓ |  |  |
| 2 | `time` | bigint | ✓ |  |  |
| 3 | `distinct_id` | text | ✓ |  |  |
| 4 | `insert_id` | text | ✓ |  |  |
| 5 | `properties` | text | ✓ |  |  |
| 6 | `metadata` | text | ✓ |  |  |
| 7 | `created_at` | double | ✓ |  |  |

#### `tryedencom.mixpanel_events_temp_ocjk`

Rows: **~1,131,612** · Total: 3.2 GB (table 2.0 GB, indexes 0 B, toast 1.3 GB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `event` | text | ✓ |  |  |
| 2 | `time` | bigint | ✓ |  |  |
| 3 | `distinct_id` | text | ✓ |  |  |
| 4 | `insert_id` | text | ✓ |  |  |
| 5 | `properties` | text | ✓ |  |  |
| 6 | `metadata` | text | ✓ |  |  |
| 7 | `created_at` | double | ✓ |  |  |

#### `tryedencom.mixpanel_events_temp_plsj`

Rows: **~1,199,324** · Total: 3.7 GB (table 2.1 GB, indexes 0 B, toast 1.6 GB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `event` | text | ✓ |  |  |
| 2 | `time` | bigint | ✓ |  |  |
| 3 | `distinct_id` | text | ✓ |  |  |
| 4 | `insert_id` | text | ✓ |  |  |
| 5 | `properties` | text | ✓ |  |  |
| 6 | `metadata` | text | ✓ |  |  |
| 7 | `created_at` | double | ✓ |  |  |

#### `tryedencom.mixpanel_events_temp_zliu`

Rows: **~0** · Total: 8.0 KB (table 0 B, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `event` | text | ✓ |  |  |
| 2 | `time` | bigint | ✓ |  |  |
| 3 | `distinct_id` | text | ✓ |  |  |
| 4 | `insert_id` | text | ✓ |  |  |
| 5 | `properties` | text | ✓ |  |  |
| 6 | `metadata` | text | ✓ |  |  |
| 7 | `created_at` | double | ✓ |  |  |

#### `tryedencom.reporting_attributions`

Rows: **4,502** · Total: 1.0 MB (table 432 KB, indexes 552 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `order_event_id` | text | · | PK |  |
| 2 | `attribution_window` | text | · | PK |  |
| 3 | `attributed` | boolean | · |  |  |
| 4 | `touch_delivery_id` | text | ✓ |  |  |
| 5 | `touch_type` | text | ✓ |  |  |
| 6 | `touch_at` | timestamptz | ✓ |  |  |
| 7 | `touch_campaign_id` | integer | ✓ |  |  |
| 8 | `touch_channel` | text | ✓ |  |  |
| 9 | `order_ts` | timestamptz | · |  |  |
| 10 | `order_total` | numeric(10,2) | ✓ |  |  |
| 11 | `outcome_stage` | text | ✓ |  |  |
| 12 | `computed_at` | timestamptz | · |  | now() |

#### `tryedencom.reporting_campaign_stage_map`

Rows: **391** · Total: 160 KB (table 80.0 KB, indexes 40.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `campaign_id` | integer | · | PK |  |
| 2 | `campaign_name` | text | · |  |  |
| 3 | `stage` | text | · |  |  |
| 4 | `product` | text | ✓ |  |  |
| 5 | `mapping_source` | text | · |  |  |
| 6 | `last_seen_at` | timestamptz | · |  | now() |
| 7 | `created_at` | timestamptz | · |  | now() |

#### `tryedencom.reporting_daily_metrics`

Rows: **2,351** · Total: 520 KB (table 216 KB, indexes 264 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `metric_date` | date | · | PK |  |
| 2 | `attribution_window` | text | · | PK |  |
| 3 | `campaign_id` | integer | · | PK |  |
| 4 | `channel` | text | · | PK |  |
| 5 | `sends` | integer | · |  |  |
| 6 | `opens` | integer | · |  |  |
| 7 | `clicks` | integer | · |  |  |
| 8 | `orders_attributed` | integer | · |  |  |
| 9 | `revenue_attributed` | numeric(12,2) | · |  |  |
| 10 | `computed_at` | timestamptz | · |  | now() |

#### `tryedencom.reporting_daily_order_totals`

Rows: **29** · Total: 56.0 KB (table 8.0 KB, indexes 16.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `metric_date` | date | · | PK |  |
| 2 | `orders_total` | integer | · |  |  |
| 3 | `revenue_total` | numeric(12,2) | · |  |  |
| 4 | `computed_at` | timestamptz | · |  | now() |

#### `tryedencom.reporting_deliveries`

Rows: **~10,566,512** · Total: 5.0 GB (table 3.1 GB, indexes 1.9 GB, toast 928 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `delivery_id` | text | · | PK |  |
| 2 | `customer_id` | text | ✓ |  |  |
| 3 | `recipient` | text | ✓ |  |  |
| 4 | `campaign_id` | integer | ✓ |  |  |
| 5 | `newsletter_id` | integer | ✓ |  |  |
| 6 | `channel` | text | · |  |  |
| 7 | `sent_at` | timestamptz | ✓ |  |  |
| 8 | `delivered_at` | timestamptz | ✓ |  |  |
| 9 | `opened_at` | timestamptz | ✓ |  |  |
| 10 | `clicked_at` | timestamptz | ✓ |  |  |
| 11 | `converted_at` | timestamptz | ✓ |  |  |
| 12 | `unsubscribed_at` | timestamptz | ✓ |  |  |
| 13 | `bounced_at` | timestamptz | ✓ |  |  |
| 14 | `failed_at` | timestamptz | ✓ |  |  |
| 15 | `ingested_at` | timestamptz | · |  | now() |
| 16 | `updated_at` | timestamptz | · |  | now() |

#### `tryedencom.reporting_ingestion_runs`

Rows: **21** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `run_id` | bigint | · | PK |  |
| 2 | `run_kind` | text | · |  |  |
| 3 | `started_at` | timestamptz | · |  | now() |
| 4 | `finished_at` | timestamptz | ✓ |  |  |
| 5 | `status` | text | · |  |  |
| 6 | `deliveries_pulled` | integer | ✓ |  |  |
| 7 | `orders_pulled` | integer | ✓ |  |  |
| 8 | `attributions_built` | integer | ✓ |  |  |
| 9 | `error_message` | text | ✓ |  |  |

#### `tryedencom.reporting_orders`

Rows: **2,251** · Total: 1.5 MB (table 864 KB, indexes 600 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `order_event_id` | text | · | PK |  |
| 2 | `customer_id` | text | · |  |  |
| 3 | `email` | text | ✓ |  |  |
| 4 | `order_ts` | timestamptz | · |  |  |
| 5 | `order_total` | numeric(10,2) | ✓ |  |  |
| 6 | `is_refill_order` | boolean | ✓ |  |  |
| 7 | `is_first_time_order` | boolean | ✓ |  |  |
| 8 | `drug_name` | text | ✓ |  |  |
| 9 | `product_name` | text | ✓ |  |  |
| 10 | `treatment_type` | text | ✓ |  |  |
| 11 | `product` | text | ✓ |  |  |
| 12 | `ingested_at` | timestamptz | · |  | now() |

#### `tryedencom.transformed_customerio_campaign_details`

Rows: **369** · Total: 216 KB (table 168 KB, indexes 16.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `campaign_id` | integer | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `state` | text | ✓ |  |  |
| 4 | `active` | boolean | ✓ |  |  |
| 5 | `channels` | text | ✓ |  |  |
| 6 | `actions` | text | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `first_started` | timestamp | ✓ |  |  |
| 10 | `deduplicate_id` | text | ✓ |  |  |
| 11 | `trigger_segment_ids` | text | ✓ |  |  |
| 12 | `tags` | text | ✓ |  |  |

#### `tryedencom.transformed_customerio_newsletter_details`

Rows: **664** · Total: 136 KB (table 104 KB, indexes 0 B, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `newsletter_id` | integer | ✓ |  |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `tags` | text | ✓ |  |  |
| 4 | `type` | text | ✓ |  |  |
| 5 | `created` | timestamp | ✓ |  |  |
| 6 | `sent_at` | timestamp | ✓ |  |  |
| 7 | `updated` | timestamp | ✓ |  |  |
| 8 | `content_ids` | text | ✓ |  |  |
| 9 | `deduplicate_id` | text | ✓ |  |  |

#### `tryedencom.transformed_customerio_transactional_message_details`

Rows: **5** · Total: 16.0 KB (table 8.0 KB, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `transactional_message_id` | integer | ✓ |  |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `send_to_unsubscribed` | boolean | ✓ |  |  |
| 5 | `link_tracking` | boolean | ✓ |  |  |
| 6 | `open_tracking` | boolean | ✓ |  |  |
| 7 | `hide_message_body` | boolean | ✓ |  |  |
| 8 | `queue_drafts` | text | ✓ |  |  |
| 9 | `created_at` | timestamp | ✓ |  |  |
| 10 | `updated_at` | timestamp | ✓ |  |  |

#### `tryedencom.user_properties`

Rows: **201** · Total: 176 KB (table 104 KB, indexes 32.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('tryedencom.user_properties_i… |
| 2 | `property_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  | 'manual'::text |
| 5 | `active` | boolean | · |  | true |
| 6 | `created_at` | timestamptz | · |  | CURRENT_TIMESTAMP |
| 7 | `updated_at` | timestamptz | · |  | CURRENT_TIMESTAMP |

---

### `hookmusiccom`

*Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data)* — 23 tables · 10,303,645 rows · 55.7 GB

#### `hookmusiccom.customerio_channel_metrics_attempted`

Rows: **12,088** · Total: 2.6 MB (table 1.1 MB, indexes 1.4 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `hookmusiccom.customerio_channel_metrics_bounced`

Rows: **3,128** · Total: 856 KB (table 448 KB, indexes 368 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `hookmusiccom.customerio_channel_metrics_clicked`

Rows: **328** · Total: 176 KB (table 72.0 KB, indexes 72.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `hookmusiccom.customerio_channel_metrics_converted`

Rows: **10,830** · Total: 2.2 MB (table 1.0 MB, indexes 1.1 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `hookmusiccom.customerio_channel_metrics_delivered`

Rows: **153,248** · Total: 34.6 MB (table 20.8 MB, indexes 13.8 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `hookmusiccom.customerio_channel_metrics_drafted`

Rows: **10,946** · Total: 2.5 MB (table 1.2 MB, indexes 1.3 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `hookmusiccom.customerio_channel_metrics_dropped`

Rows: **1,036** · Total: 288 KB (table 128 KB, indexes 128 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `hookmusiccom.customerio_channel_metrics_failed`

Rows: **4,768** · Total: 1.1 MB (table 472 KB, indexes 632 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `hookmusiccom.customerio_channel_metrics_opened`

Rows: **22,580** · Total: 5.4 MB (table 3.3 MB, indexes 2.1 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `hookmusiccom.customerio_channel_metrics_sent`

Rows: **277,355** · Total: 51.9 MB (table 28.0 MB, indexes 23.9 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `hookmusiccom.customerio_channel_metrics_spammed`

Rows: **2** · Total: 64.0 KB (table 8.0 KB, indexes 48.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `hookmusiccom.customerio_channel_metrics_undeliverable`

Rows: **23,215** · Total: 5.0 MB (table 2.3 MB, indexes 2.7 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `hookmusiccom.customerio_channel_metrics_unsubscribed`

Rows: **147** · Total: 96.0 KB (table 16.0 KB, indexes 48.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `hookmusiccom.event_attributes`

Rows: **23,735** · Total: 12.4 MB (table 8.7 MB, indexes 3.6 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('hookmusiccom.event_attribute… |
| 2 | `attribute_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  |  |
| 5 | `active` | boolean | · |  | true |
| 6 | `event_name` | text | · |  |  |
| 7 | `created_at` | timestamp | · |  | CURRENT_TIMESTAMP |
| 8 | `updated_at` | timestamp | · |  | CURRENT_TIMESTAMP |

#### `hookmusiccom.events_catalog`

Rows: **712** · Total: 544 KB (table 368 KB, indexes 136 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('hookmusiccom.events_catalog_… |
| 2 | `event_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  |  |
| 5 | `active` | boolean | · |  | true |
| 6 | `created_at` | timestamp | · |  | CURRENT_TIMESTAMP |
| 7 | `updated_at` | timestamp | · |  | CURRENT_TIMESTAMP |

#### `hookmusiccom.mixpanel_events`

Rows: **~8,777,107** · Total: 55.5 GB (table 10.8 GB, indexes 2.7 GB, toast 42.0 GB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `event` | text | ✓ |  |  |
| 2 | `time` | bigint | ✓ |  |  |
| 3 | `distinct_id` | text | ✓ |  |  |
| 4 | `insert_id` | text | ✓ |  |  |
| 5 | `properties` | text | ✓ |  |  |
| 6 | `metadata` | text | ✓ |  |  |
| 7 | `created_at` | numeric(20,6) | ✓ |  |  |

#### `hookmusiccom.reporting_campaign_stage_map`

Rows: **49** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `campaign_id` | integer | · | PK |  |
| 2 | `campaign_name` | text | · |  |  |
| 3 | `stage` | text | · |  |  |
| 4 | `product` | text | ✓ |  |  |
| 5 | `mapping_source` | text | · |  |  |
| 6 | `last_seen_at` | timestamptz | · |  | now() |
| 7 | `created_at` | timestamptz | · |  | now() |

#### `hookmusiccom.reporting_deliveries`

Rows: **7,380** · Total: 2.9 MB (table 1.4 MB, indexes 1.4 MB, toast 56.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `delivery_id` | text | · | PK |  |
| 2 | `customer_id` | text | ✓ |  |  |
| 3 | `recipient` | text | ✓ |  |  |
| 4 | `campaign_id` | integer | ✓ |  |  |
| 5 | `newsletter_id` | integer | ✓ |  |  |
| 6 | `channel` | text | · |  |  |
| 7 | `sent_at` | timestamptz | ✓ |  |  |
| 8 | `delivered_at` | timestamptz | ✓ |  |  |
| 9 | `opened_at` | timestamptz | ✓ |  |  |
| 10 | `clicked_at` | timestamptz | ✓ |  |  |
| 11 | `converted_at` | timestamptz | ✓ |  |  |
| 12 | `unsubscribed_at` | timestamptz | ✓ |  |  |
| 13 | `bounced_at` | timestamptz | ✓ |  |  |
| 14 | `failed_at` | timestamptz | ✓ |  |  |
| 15 | `ingested_at` | timestamptz | · |  | now() |
| 16 | `updated_at` | timestamptz | · |  | now() |

#### `hookmusiccom.transformed_customerio_campaign_details`

Rows: **49** · Total: 64.0 KB (table 16.0 KB, indexes 16.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `campaign_id` | integer | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `state` | text | ✓ |  |  |
| 4 | `active` | boolean | ✓ |  |  |
| 5 | `channels` | text | ✓ |  |  |
| 6 | `actions` | text | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `first_started` | timestamp | ✓ |  |  |
| 10 | `deduplicate_id` | text | ✓ |  |  |
| 11 | `trigger_segment_ids` | text | ✓ |  |  |
| 12 | `tags` | text | ✓ |  |  |

#### `hookmusiccom.transformed_customerio_journey_metrics`

Rows: **974,884** · Total: 124 MB (table 124 MB, indexes 0 B, toast 64.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | text | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | text | · |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `playbook_type` | text | ✓ |  |  |
| 6 | `explanation` | text | ✓ |  |  |
| 7 | `metric` | text | ✓ |  |  |
| 8 | `delay_ends_at` | timestamp | ✓ |  |  |
| 9 | `started_campaign_at` | timestamp | ✓ |  |  |
| 10 | `created_at` | timestamp | ✓ |  |  |

#### `hookmusiccom.transformed_customerio_newsletter_details`

Rows: **30** · Total: 16.0 KB (table 8.0 KB, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `newsletter_id` | integer | ✓ |  |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `tags` | text | ✓ |  |  |
| 4 | `type` | text | ✓ |  |  |
| 5 | `created` | timestamp | ✓ |  |  |
| 6 | `sent_at` | timestamp | ✓ |  |  |
| 7 | `updated` | timestamp | ✓ |  |  |
| 8 | `content_ids` | text | ✓ |  |  |
| 9 | `deduplicate_id` | text | ✓ |  |  |

#### `hookmusiccom.transformed_customerio_transactional_message_details`

Rows: **1** · Total: 16.0 KB (table 8.0 KB, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `transactional_message_id` | integer | ✓ |  |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `send_to_unsubscribed` | boolean | ✓ |  |  |
| 5 | `link_tracking` | boolean | ✓ |  |  |
| 6 | `open_tracking` | boolean | ✓ |  |  |
| 7 | `hide_message_body` | boolean | ✓ |  |  |
| 8 | `queue_drafts` | text | ✓ |  |  |
| 9 | `created_at` | timestamp | ✓ |  |  |
| 10 | `updated_at` | timestamp | ✓ |  |  |

#### `hookmusiccom.user_properties`

Rows: **27** · Total: 88.0 KB (table 24.0 KB, indexes 32.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('hookmusiccom.user_properties… |
| 2 | `property_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  |  |
| 5 | `active` | boolean | · |  | true |
| 6 | `created_at` | timestamp | · |  | CURRENT_TIMESTAMP |
| 7 | `updated_at` | timestamp | · |  | CURRENT_TIMESTAMP |

---

### `kiaoracom`

*Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data)* — 23 tables · 656,149 rows · 125 MB

#### `kiaoracom.customerio_channel_metrics_attempted`

Rows: **1,450** · Total: 424 KB (table 152 KB, indexes 232 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `kiaoracom.customerio_channel_metrics_bounced`

Rows: **660** · Total: 264 KB (table 112 KB, indexes 120 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `kiaoracom.customerio_channel_metrics_clicked`

Rows: **4,384** · Total: 1.6 MB (table 1.0 MB, indexes 504 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `kiaoracom.customerio_channel_metrics_converted`

Rows: **1,441** · Total: 400 KB (table 144 KB, indexes 216 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `kiaoracom.customerio_channel_metrics_delivered`

Rows: **104,793** · Total: 25.6 MB (table 15.5 MB, indexes 10.0 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `kiaoracom.customerio_channel_metrics_drafted`

Rows: **1,545** · Total: 408 KB (table 160 KB, indexes 208 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `kiaoracom.customerio_channel_metrics_dropped`

Rows: **998** · Total: 312 KB (table 136 KB, indexes 136 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `kiaoracom.customerio_channel_metrics_failed`

Rows: **1,427** · Total: 416 KB (table 144 KB, indexes 232 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `kiaoracom.customerio_channel_metrics_opened`

Rows: **52,150** · Total: 12.8 MB (table 8.1 MB, indexes 4.6 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `kiaoracom.customerio_channel_metrics_sent`

Rows: **107,593** · Total: 21.3 MB (table 11.2 MB, indexes 10.1 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `kiaoracom.customerio_channel_metrics_spammed`

Rows: **31** · Total: 64.0 KB (table 8.0 KB, indexes 48.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `kiaoracom.customerio_channel_metrics_undeliverable`

Rows: **0** · Total: 32.0 KB (table 0 B, indexes 24.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `kiaoracom.customerio_channel_metrics_unsubscribed`

Rows: **405** · Total: 184 KB (table 48.0 KB, indexes 104 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | varchar | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | varchar | ✓ |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `channel_name` | varchar | ✓ |  |  |
| 6 | `proxied` | boolean | ✓ |  |  |
| 7 | `prefetched` | boolean | ✓ |  |  |
| 8 | `machine` | boolean | ✓ |  |  |
| 9 | `user_agent` | varchar | ✓ |  |  |
| 10 | `email_client` | varchar | ✓ |  |  |
| 11 | `inbox_domain` | varchar | ✓ |  |  |
| 12 | `inbox_provider` | varchar | ✓ |  |  |
| 13 | `mx_host` | varchar | ✓ |  |  |
| 14 | `created_at` | timestamp | ✓ |  |  |

#### `kiaoracom.event_attributes`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('kiaoracom.event_attributes_i… |
| 2 | `attribute_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  |  |
| 5 | `active` | boolean | · |  | true |
| 6 | `event_name` | text | · |  |  |
| 7 | `created_at` | timestamp | · |  | CURRENT_TIMESTAMP |
| 8 | `updated_at` | timestamp | · |  | CURRENT_TIMESTAMP |

#### `kiaoracom.events_catalog`

Rows: **1** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('kiaoracom.events_catalog_id_… |
| 2 | `event_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  |  |
| 5 | `active` | boolean | · |  | true |
| 6 | `created_at` | timestamp | · |  | CURRENT_TIMESTAMP |
| 7 | `updated_at` | timestamp | · |  | CURRENT_TIMESTAMP |

#### `kiaoracom.mixpanel_events`

Rows: **1** · Total: 128 KB (table 8.0 KB, indexes 112 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `event` | text | ✓ |  |  |
| 2 | `time` | bigint | ✓ |  |  |
| 3 | `distinct_id` | text | ✓ |  |  |
| 4 | `insert_id` | text | ✓ |  |  |
| 5 | `properties` | text | ✓ |  |  |
| 6 | `metadata` | text | ✓ |  |  |
| 7 | `created_at` | numeric(20,6) | ✓ |  |  |

#### `kiaoracom.reporting_campaign_stage_map`

Rows: **143** · Total: 88.0 KB (table 32.0 KB, indexes 16.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `campaign_id` | integer | · | PK |  |
| 2 | `campaign_name` | text | · |  |  |
| 3 | `stage` | text | · |  |  |
| 4 | `product` | text | ✓ |  |  |
| 5 | `mapping_source` | text | · |  |  |
| 6 | `last_seen_at` | timestamptz | · |  | now() |
| 7 | `created_at` | timestamptz | · |  | now() |

#### `kiaoracom.reporting_deliveries`

Rows: **45,724** · Total: 18.7 MB (table 10.4 MB, indexes 8.2 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `delivery_id` | text | · | PK |  |
| 2 | `customer_id` | text | ✓ |  |  |
| 3 | `recipient` | text | ✓ |  |  |
| 4 | `campaign_id` | integer | ✓ |  |  |
| 5 | `newsletter_id` | integer | ✓ |  |  |
| 6 | `channel` | text | · |  |  |
| 7 | `sent_at` | timestamptz | ✓ |  |  |
| 8 | `delivered_at` | timestamptz | ✓ |  |  |
| 9 | `opened_at` | timestamptz | ✓ |  |  |
| 10 | `clicked_at` | timestamptz | ✓ |  |  |
| 11 | `converted_at` | timestamptz | ✓ |  |  |
| 12 | `unsubscribed_at` | timestamptz | ✓ |  |  |
| 13 | `bounced_at` | timestamptz | ✓ |  |  |
| 14 | `failed_at` | timestamptz | ✓ |  |  |
| 15 | `ingested_at` | timestamptz | · |  | now() |
| 16 | `updated_at` | timestamptz | · |  | now() |

#### `kiaoracom.transformed_customerio_campaign_details`

Rows: **128** · Total: 96.0 KB (table 48.0 KB, indexes 16.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `campaign_id` | integer | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `state` | text | ✓ |  |  |
| 4 | `active` | boolean | ✓ |  |  |
| 5 | `channels` | text | ✓ |  |  |
| 6 | `actions` | text | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `first_started` | timestamp | ✓ |  |  |
| 10 | `deduplicate_id` | text | ✓ |  |  |
| 11 | `trigger_segment_ids` | text | ✓ |  |  |
| 12 | `tags` | text | ✓ |  |  |

#### `kiaoracom.transformed_customerio_journey_metrics`

Rows: **333,182** · Total: 41.8 MB (table 41.8 MB, indexes 0 B, toast 48.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `internal_customer_id` | text | ✓ |  |  |
| 2 | `playbook_id` | integer | ✓ |  |  |
| 3 | `type` | text | · |  |  |
| 4 | `channel` | integer | ✓ |  |  |
| 5 | `playbook_type` | text | ✓ |  |  |
| 6 | `explanation` | text | ✓ |  |  |
| 7 | `metric` | text | ✓ |  |  |
| 8 | `delay_ends_at` | timestamp | ✓ |  |  |
| 9 | `started_campaign_at` | timestamp | ✓ |  |  |
| 10 | `created_at` | timestamp | ✓ |  |  |

#### `kiaoracom.transformed_customerio_newsletter_details`

Rows: **28** · Total: 16.0 KB (table 8.0 KB, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `newsletter_id` | integer | ✓ |  |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `tags` | text | ✓ |  |  |
| 4 | `type` | text | ✓ |  |  |
| 5 | `created` | timestamp | ✓ |  |  |
| 6 | `sent_at` | timestamp | ✓ |  |  |
| 7 | `updated` | timestamp | ✓ |  |  |
| 8 | `content_ids` | text | ✓ |  |  |
| 9 | `deduplicate_id` | text | ✓ |  |  |

#### `kiaoracom.transformed_customerio_transactional_message_details`

Rows: **47** · Total: 16.0 KB (table 8.0 KB, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `transactional_message_id` | integer | ✓ |  |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `send_to_unsubscribed` | boolean | ✓ |  |  |
| 5 | `link_tracking` | boolean | ✓ |  |  |
| 6 | `open_tracking` | boolean | ✓ |  |  |
| 7 | `hide_message_body` | boolean | ✓ |  |  |
| 8 | `queue_drafts` | text | ✓ |  |  |
| 9 | `created_at` | timestamp | ✓ |  |  |
| 10 | `updated_at` | timestamp | ✓ |  |  |

#### `kiaoracom.user_properties`

Rows: **18** · Total: 80.0 KB (table 16.0 KB, indexes 32.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('kiaoracom.user_properties_id… |
| 2 | `property_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  |  |
| 5 | `active` | boolean | · |  | true |
| 6 | `created_at` | timestamp | · |  | CURRENT_TIMESTAMP |
| 7 | `updated_at` | timestamp | · |  | CURRENT_TIMESTAMP |

---

### `weglowapp`

*Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data)* — 17 tables · 51,373 rows · 42.8 MB

#### `weglowapp.event_attributes`

Rows: **596** · Total: 264 KB (table 120 KB, indexes 104 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('weglowapp.event_attributes_i… |
| 2 | `attribute_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  | 'manual'::text |
| 5 | `active` | boolean | · |  | true |
| 6 | `event_name` | text | · |  |  |
| 7 | `created_at` | timestamptz | · |  | CURRENT_TIMESTAMP |
| 8 | `updated_at` | timestamptz | · |  | CURRENT_TIMESTAMP |

#### `weglowapp.events_catalog`

Rows: **71** · Total: 80.0 KB (table 16.0 KB, indexes 32.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('weglowapp.events_catalog_id_… |
| 2 | `event_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  | 'manual'::text |
| 5 | `active` | boolean | · |  | true |
| 6 | `created_at` | timestamptz | · |  | CURRENT_TIMESTAMP |
| 7 | `updated_at` | timestamptz | · |  | CURRENT_TIMESTAMP |

#### `weglowapp.transformed_braze_campaign_details`

Rows: **886** · Total: 312 KB (table 184 KB, indexes 96.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `campaign_id` | text | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `is_archived` | boolean | ✓ |  |  |
| 5 | `is_enabled` | boolean | ✓ |  |  |
| 6 | `is_draft` | boolean | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `schedule_type` | text | ✓ |  |  |
| 10 | `channels` | text | ✓ |  |  |
| 11 | `first_sent` | text | ✓ |  |  |
| 12 | `last_sent` | text | ✓ |  |  |
| 13 | `messages` | integer | ✓ |  |  |
| 14 | `goal` | text | ✓ |  |  |
| 15 | `stage` | text | ✓ |  |  |

#### `weglowapp.transformed_braze_canvas_details`

Rows: **476** · Total: 248 KB (table 152 KB, indexes 56.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `canvas_id` | text | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `is_archived` | boolean | ✓ |  |  |
| 5 | `is_enabled` | boolean | ✓ |  |  |
| 6 | `is_draft` | boolean | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `schedule_type` | text | ✓ |  |  |
| 10 | `channels` | text | ✓ |  |  |
| 11 | `first_sent` | text | ✓ |  |  |
| 12 | `last_sent` | text | ✓ |  |  |
| 13 | `messages` | integer | ✓ |  |  |
| 14 | `goal` | text | ✓ |  |  |
| 15 | `stage` | text | ✓ |  |  |

#### `weglowapp.transformed_braze_canvas_details_temp_izvd`

Rows: **~231** · Total: 128 KB (table 56.0 KB, indexes 40.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `canvas_id` | text | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `is_archived` | boolean | ✓ |  |  |
| 5 | `is_enabled` | boolean | ✓ |  |  |
| 6 | `is_draft` | boolean | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `schedule_type` | text | ✓ |  |  |
| 10 | `channels` | text | ✓ |  |  |
| 11 | `first_sent` | text | ✓ |  |  |
| 12 | `last_sent` | text | ✓ |  |  |
| 13 | `messages` | integer | ✓ |  |  |
| 14 | `goal` | text | ✓ |  |  |
| 15 | `stage` | text | ✓ |  |  |

#### `weglowapp.transformed_braze_canvas_details_temp_oblc`

Rows: **~232** · Total: 136 KB (table 64.0 KB, indexes 40.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `canvas_id` | text | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `is_archived` | boolean | ✓ |  |  |
| 5 | `is_enabled` | boolean | ✓ |  |  |
| 6 | `is_draft` | boolean | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `schedule_type` | text | ✓ |  |  |
| 10 | `channels` | text | ✓ |  |  |
| 11 | `first_sent` | text | ✓ |  |  |
| 12 | `last_sent` | text | ✓ |  |  |
| 13 | `messages` | integer | ✓ |  |  |
| 14 | `goal` | text | ✓ |  |  |
| 15 | `stage` | text | ✓ |  |  |

#### `weglowapp.transformed_braze_canvas_details_temp_pwvr`

Rows: **~231** · Total: 128 KB (table 56.0 KB, indexes 40.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `canvas_id` | text | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `is_archived` | boolean | ✓ |  |  |
| 5 | `is_enabled` | boolean | ✓ |  |  |
| 6 | `is_draft` | boolean | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `schedule_type` | text | ✓ |  |  |
| 10 | `channels` | text | ✓ |  |  |
| 11 | `first_sent` | text | ✓ |  |  |
| 12 | `last_sent` | text | ✓ |  |  |
| 13 | `messages` | integer | ✓ |  |  |
| 14 | `goal` | text | ✓ |  |  |
| 15 | `stage` | text | ✓ |  |  |

#### `weglowapp.transformed_braze_canvas_details_temp_qdla`

Rows: **~232** · Total: 136 KB (table 64.0 KB, indexes 40.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `canvas_id` | text | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `is_archived` | boolean | ✓ |  |  |
| 5 | `is_enabled` | boolean | ✓ |  |  |
| 6 | `is_draft` | boolean | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `schedule_type` | text | ✓ |  |  |
| 10 | `channels` | text | ✓ |  |  |
| 11 | `first_sent` | text | ✓ |  |  |
| 12 | `last_sent` | text | ✓ |  |  |
| 13 | `messages` | integer | ✓ |  |  |
| 14 | `goal` | text | ✓ |  |  |
| 15 | `stage` | text | ✓ |  |  |

#### `weglowapp.transformed_braze_canvas_details_temp_rubb`

Rows: **~231** · Total: 176 KB (table 104 KB, indexes 40.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `canvas_id` | text | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `is_archived` | boolean | ✓ |  |  |
| 5 | `is_enabled` | boolean | ✓ |  |  |
| 6 | `is_draft` | boolean | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `schedule_type` | text | ✓ |  |  |
| 10 | `channels` | text | ✓ |  |  |
| 11 | `first_sent` | text | ✓ |  |  |
| 12 | `last_sent` | text | ✓ |  |  |
| 13 | `messages` | integer | ✓ |  |  |
| 14 | `goal` | text | ✓ |  |  |
| 15 | `stage` | text | ✓ |  |  |

#### `weglowapp.transformed_braze_canvas_details_temp_tfjm`

Rows: **~232** · Total: 128 KB (table 56.0 KB, indexes 40.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `canvas_id` | text | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `is_archived` | boolean | ✓ |  |  |
| 5 | `is_enabled` | boolean | ✓ |  |  |
| 6 | `is_draft` | boolean | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `schedule_type` | text | ✓ |  |  |
| 10 | `channels` | text | ✓ |  |  |
| 11 | `first_sent` | text | ✓ |  |  |
| 12 | `last_sent` | text | ✓ |  |  |
| 13 | `messages` | integer | ✓ |  |  |
| 14 | `goal` | text | ✓ |  |  |
| 15 | `stage` | text | ✓ |  |  |

#### `weglowapp.transformed_braze_canvas_details_temp_whfa`

Rows: **~232** · Total: 152 KB (table 80.0 KB, indexes 40.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `canvas_id` | text | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `is_archived` | boolean | ✓ |  |  |
| 5 | `is_enabled` | boolean | ✓ |  |  |
| 6 | `is_draft` | boolean | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `schedule_type` | text | ✓ |  |  |
| 10 | `channels` | text | ✓ |  |  |
| 11 | `first_sent` | text | ✓ |  |  |
| 12 | `last_sent` | text | ✓ |  |  |
| 13 | `messages` | integer | ✓ |  |  |
| 14 | `goal` | text | ✓ |  |  |
| 15 | `stage` | text | ✓ |  |  |

#### `weglowapp.transformed_braze_canvas_details_temp_zwnb`

Rows: **~231** · Total: 128 KB (table 56.0 KB, indexes 40.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `canvas_id` | text | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `is_archived` | boolean | ✓ |  |  |
| 5 | `is_enabled` | boolean | ✓ |  |  |
| 6 | `is_draft` | boolean | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `schedule_type` | text | ✓ |  |  |
| 10 | `channels` | text | ✓ |  |  |
| 11 | `first_sent` | text | ✓ |  |  |
| 12 | `last_sent` | text | ✓ |  |  |
| 13 | `messages` | integer | ✓ |  |  |
| 14 | `goal` | text | ✓ |  |  |
| 15 | `stage` | text | ✓ |  |  |

#### `weglowapp.transformed_canvas_steps`

Rows: **14,170** · Total: 11.0 MB (table 4.9 MB, indexes 6.0 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `time` | timestamp | ✓ |  |  |
| 2 | `canvas_id` | text | ✓ |  |  |
| 3 | `step_id` | text | ✓ |  |  |
| 4 | `step_name` | text | ✓ |  |  |
| 5 | `revenue` | double | ✓ |  |  |
| 6 | `conversions` | integer | ✓ |  |  |
| 7 | `channels` | text | ✓ |  |  |
| 8 | `unique_recipients` | integer | ✓ |  |  |
| 9 | `sent` | integer | ✓ |  |  |
| 10 | `total_opens` | integer | ✓ |  |  |
| 11 | `clicks` | integer | ✓ |  |  |

#### `weglowapp.transformed_channels_campaign`

Rows: **2,713** · Total: 2.3 MB (table 1.2 MB, indexes 1.0 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `time` | timestamp | ✓ |  |  |
| 2 | `channel_name` | text | ✓ |  |  |
| 3 | `type` | text | ✓ |  |  |
| 4 | `id` | text | ✓ |  |  |
| 5 | `sends` | integer | ✓ |  |  |
| 6 | `opens` | integer | ✓ |  |  |
| 7 | `unique_opens` | integer | ✓ |  |  |
| 8 | `clicks` | integer | ✓ |  |  |
| 9 | `unique_clicks` | integer | ✓ |  |  |
| 10 | `delivered` | integer | ✓ |  |  |
| 11 | `direct_opens` | integer | ✓ |  |  |
| 12 | `total_opens` | integer | ✓ |  |  |
| 13 | `bounces` | integer | ✓ |  |  |
| 14 | `body_clicks` | integer | ✓ |  |  |
| 15 | `undelivered` | integer | ✓ |  |  |
| 16 | `delivery_failed` | integer | ✓ |  |  |
| 17 | `errors` | integer | ✓ |  |  |
| 18 | `unsubscribes` | integer | ✓ |  |  |
| 19 | `reported_spam` | integer | ✓ |  |  |
| 20 | `sent_to_carrier` | integer | ✓ |  |  |
| 21 | `rejected` | integer | ✓ |  |  |
| 22 | `opt_out` | integer | ✓ |  |  |
| 23 | `help` | integer | ✓ |  |  |
| 24 | `failed` | integer | ✓ |  |  |
| 25 | `read` | integer | ✓ |  |  |
| 26 | `total_clicks` | integer | ✓ |  |  |
| 27 | `total_dismissals` | integer | ✓ |  |  |
| 28 | `total_impressions` | integer | ✓ |  |  |
| 29 | `unique_dismissals` | integer | ✓ |  |  |
| 30 | `unique_impressions` | integer | ✓ |  |  |
| 31 | `impressions` | integer | ✓ |  |  |
| 32 | `first_button_clicks` | integer | ✓ |  |  |
| 33 | `second_button_clicks` | integer | ✓ |  |  |
| 34 | `enrolled` | integer | ✓ |  |  |
| 35 | `conversions` | integer | ✓ |  |  |
| 36 | `revenue` | double | ✓ |  |  |

#### `weglowapp.transformed_channels_canvas`

Rows: **22,932** · Total: 21.4 MB (table 11.2 MB, indexes 10.2 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `time` | timestamp | ✓ |  |  |
| 2 | `channel_name` | text | ✓ |  |  |
| 3 | `type` | text | ✓ |  |  |
| 4 | `id` | text | ✓ |  |  |
| 5 | `step_id` | text | ✓ |  |  |
| 6 | `sends` | integer | ✓ |  |  |
| 7 | `opens` | integer | ✓ |  |  |
| 8 | `unique_opens` | integer | ✓ |  |  |
| 9 | `clicks` | integer | ✓ |  |  |
| 10 | `unique_clicks` | integer | ✓ |  |  |
| 11 | `delivered` | integer | ✓ |  |  |
| 12 | `direct_opens` | integer | ✓ |  |  |
| 13 | `total_opens` | integer | ✓ |  |  |
| 14 | `bounces` | integer | ✓ |  |  |
| 15 | `body_clicks` | integer | ✓ |  |  |
| 16 | `undelivered` | integer | ✓ |  |  |
| 17 | `delivery_failed` | integer | ✓ |  |  |
| 18 | `errors` | integer | ✓ |  |  |
| 19 | `unsubscribes` | integer | ✓ |  |  |
| 20 | `reported_spam` | integer | ✓ |  |  |
| 21 | `sent_to_carrier` | integer | ✓ |  |  |
| 22 | `rejected` | integer | ✓ |  |  |
| 23 | `opt_out` | integer | ✓ |  |  |
| 24 | `help` | integer | ✓ |  |  |
| 25 | `failed` | integer | ✓ |  |  |
| 26 | `read` | integer | ✓ |  |  |
| 27 | `total_clicks` | integer | ✓ |  |  |
| 28 | `total_dismissals` | integer | ✓ |  |  |
| 29 | `total_impressions` | integer | ✓ |  |  |
| 30 | `unique_dismissals` | integer | ✓ |  |  |
| 31 | `unique_impressions` | integer | ✓ |  |  |
| 32 | `impressions` | integer | ✓ |  |  |
| 33 | `first_button_clicks` | integer | ✓ |  |  |
| 34 | `second_button_clicks` | integer | ✓ |  |  |
| 35 | `enrolled` | integer | ✓ |  |  |

#### `weglowapp.transformed_variants`

Rows: **7,625** · Total: 6.0 MB (table 2.4 MB, indexes 3.6 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `variant_id` | text | ✓ |  |  |
| 2 | `type` | text | ✓ |  |  |
| 3 | `id` | text | ✓ |  |  |
| 4 | `time` | timestamp | ✓ |  |  |
| 5 | `variant_name` | text | ✓ |  |  |
| 6 | `total_entries` | integer | ✓ |  |  |
| 7 | `revenue` | double | ✓ |  |  |
| 8 | `unique_recipients` | integer | ✓ |  |  |
| 9 | `conversions` | integer | ✓ |  |  |
| 10 | `is_control_group` | boolean | ✓ |  |  |

#### `weglowapp.user_properties`

Rows: **52** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('weglowapp.user_properties_id… |
| 2 | `property_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  |  |
| 5 | `active` | boolean | · |  | true |
| 6 | `created_at` | timestamp | · |  | CURRENT_TIMESTAMP |
| 7 | `updated_at` | timestamp | · |  | CURRENT_TIMESTAMP |

---

### `struthealthcom`

*Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data)* — 6 tables · 14,180 rows · 10.4 MB

#### `struthealthcom.transformed_braze_campaign_details`

Rows: **416** · Total: 176 KB (table 88.0 KB, indexes 56.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `campaign_id` | text | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `is_archived` | boolean | ✓ |  |  |
| 5 | `is_enabled` | boolean | ✓ |  |  |
| 6 | `is_draft` | boolean | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `schedule_type` | text | ✓ |  |  |
| 10 | `channels` | text | ✓ |  |  |
| 11 | `first_sent` | text | ✓ |  |  |
| 12 | `last_sent` | text | ✓ |  |  |
| 13 | `messages` | integer | ✓ |  |  |
| 14 | `goal` | text | ✓ |  |  |
| 15 | `stage` | text | ✓ |  |  |

#### `struthealthcom.transformed_braze_canvas_details`

Rows: **156** · Total: 120 KB (table 40.0 KB, indexes 40.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `canvas_id` | text | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `is_archived` | boolean | ✓ |  |  |
| 5 | `is_enabled` | boolean | ✓ |  |  |
| 6 | `is_draft` | boolean | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `schedule_type` | text | ✓ |  |  |
| 10 | `channels` | text | ✓ |  |  |
| 11 | `first_sent` | text | ✓ |  |  |
| 12 | `last_sent` | text | ✓ |  |  |
| 13 | `messages` | integer | ✓ |  |  |
| 14 | `goal` | text | ✓ |  |  |
| 15 | `stage` | text | ✓ |  |  |

#### `struthealthcom.transformed_canvas_steps`

Rows: **5,444** · Total: 3.5 MB (table 1.7 MB, indexes 1.7 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `time` | timestamp | ✓ |  |  |
| 2 | `canvas_id` | text | ✓ |  |  |
| 3 | `step_id` | text | ✓ |  |  |
| 4 | `step_name` | text | ✓ |  |  |
| 5 | `revenue` | double | ✓ |  |  |
| 6 | `conversions` | integer | ✓ |  |  |
| 7 | `channels` | text | ✓ |  |  |
| 8 | `unique_recipients` | integer | ✓ |  |  |
| 9 | `sent` | integer | ✓ |  |  |
| 10 | `total_opens` | integer | ✓ |  |  |
| 11 | `clicks` | integer | ✓ |  |  |

#### `struthealthcom.transformed_channels_campaign`

Rows: **551** · Total: 528 KB (table 240 KB, indexes 248 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `time` | timestamp | ✓ |  |  |
| 2 | `channel_name` | text | ✓ |  |  |
| 3 | `type` | text | ✓ |  |  |
| 4 | `id` | text | ✓ |  |  |
| 5 | `sends` | integer | ✓ |  |  |
| 6 | `opens` | integer | ✓ |  |  |
| 7 | `unique_opens` | integer | ✓ |  |  |
| 8 | `clicks` | integer | ✓ |  |  |
| 9 | `unique_clicks` | integer | ✓ |  |  |
| 10 | `delivered` | integer | ✓ |  |  |
| 11 | `direct_opens` | integer | ✓ |  |  |
| 12 | `total_opens` | integer | ✓ |  |  |
| 13 | `bounces` | integer | ✓ |  |  |
| 14 | `body_clicks` | integer | ✓ |  |  |
| 15 | `undelivered` | integer | ✓ |  |  |
| 16 | `delivery_failed` | integer | ✓ |  |  |
| 17 | `errors` | integer | ✓ |  |  |
| 18 | `unsubscribes` | integer | ✓ |  |  |
| 19 | `reported_spam` | integer | ✓ |  |  |
| 20 | `sent_to_carrier` | integer | ✓ |  |  |
| 21 | `rejected` | integer | ✓ |  |  |
| 22 | `opt_out` | integer | ✓ |  |  |
| 23 | `help` | integer | ✓ |  |  |
| 24 | `failed` | integer | ✓ |  |  |
| 25 | `read` | integer | ✓ |  |  |
| 26 | `total_clicks` | integer | ✓ |  |  |
| 27 | `total_dismissals` | integer | ✓ |  |  |
| 28 | `total_impressions` | integer | ✓ |  |  |
| 29 | `unique_dismissals` | integer | ✓ |  |  |
| 30 | `unique_impressions` | integer | ✓ |  |  |
| 31 | `impressions` | integer | ✓ |  |  |
| 32 | `first_button_clicks` | integer | ✓ |  |  |
| 33 | `second_button_clicks` | integer | ✓ |  |  |
| 34 | `enrolled` | integer | ✓ |  |  |
| 35 | `conversions` | integer | ✓ |  |  |
| 36 | `revenue` | double | ✓ |  |  |

#### `struthealthcom.transformed_channels_canvas`

Rows: **5,502** · Total: 4.4 MB (table 2.6 MB, indexes 1.8 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `time` | timestamp | ✓ |  |  |
| 2 | `channel_name` | text | ✓ |  |  |
| 3 | `type` | text | ✓ |  |  |
| 4 | `id` | text | ✓ |  |  |
| 5 | `step_id` | text | ✓ |  |  |
| 6 | `sends` | integer | ✓ |  |  |
| 7 | `opens` | integer | ✓ |  |  |
| 8 | `unique_opens` | integer | ✓ |  |  |
| 9 | `clicks` | integer | ✓ |  |  |
| 10 | `unique_clicks` | integer | ✓ |  |  |
| 11 | `delivered` | integer | ✓ |  |  |
| 12 | `direct_opens` | integer | ✓ |  |  |
| 13 | `total_opens` | integer | ✓ |  |  |
| 14 | `bounces` | integer | ✓ |  |  |
| 15 | `body_clicks` | integer | ✓ |  |  |
| 16 | `undelivered` | integer | ✓ |  |  |
| 17 | `delivery_failed` | integer | ✓ |  |  |
| 18 | `errors` | integer | ✓ |  |  |
| 19 | `unsubscribes` | integer | ✓ |  |  |
| 20 | `reported_spam` | integer | ✓ |  |  |
| 21 | `sent_to_carrier` | integer | ✓ |  |  |
| 22 | `rejected` | integer | ✓ |  |  |
| 23 | `opt_out` | integer | ✓ |  |  |
| 24 | `help` | integer | ✓ |  |  |
| 25 | `failed` | integer | ✓ |  |  |
| 26 | `read` | integer | ✓ |  |  |
| 27 | `total_clicks` | integer | ✓ |  |  |
| 28 | `total_dismissals` | integer | ✓ |  |  |
| 29 | `total_impressions` | integer | ✓ |  |  |
| 30 | `unique_dismissals` | integer | ✓ |  |  |
| 31 | `unique_impressions` | integer | ✓ |  |  |
| 32 | `impressions` | integer | ✓ |  |  |
| 33 | `first_button_clicks` | integer | ✓ |  |  |
| 34 | `second_button_clicks` | integer | ✓ |  |  |
| 35 | `enrolled` | integer | ✓ |  |  |

#### `struthealthcom.transformed_variants`

Rows: **2,111** · Total: 1.6 MB (table 696 KB, indexes 936 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `variant_id` | text | ✓ |  |  |
| 2 | `type` | text | ✓ |  |  |
| 3 | `id` | text | ✓ |  |  |
| 4 | `time` | timestamp | ✓ |  |  |
| 5 | `variant_name` | text | ✓ |  |  |
| 6 | `total_entries` | integer | ✓ |  |  |
| 7 | `revenue` | double | ✓ |  |  |
| 8 | `unique_recipients` | integer | ✓ |  |  |
| 9 | `conversions` | integer | ✓ |  |  |
| 10 | `is_control_group` | boolean | ✓ |  |  |

---

### `helimedscom`

*Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data)* — 10 tables · 17,834 rows · 9.2 MB

#### `helimedscom.reporting_attributions`

Rows: **0** · Total: 40.0 KB (table 0 B, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `order_event_id` | text | · | PK |  |
| 2 | `attribution_window` | text | · | PK |  |
| 3 | `attributed` | boolean | · |  |  |
| 4 | `touch_delivery_id` | text | ✓ |  |  |
| 5 | `touch_type` | text | ✓ |  |  |
| 6 | `touch_at` | timestamptz | ✓ |  |  |
| 7 | `touch_campaign_id` | integer | ✓ |  |  |
| 8 | `touch_channel` | text | ✓ |  |  |
| 9 | `order_ts` | timestamptz | · |  |  |
| 10 | `order_total` | numeric(10,2) | ✓ |  |  |
| 11 | `outcome_stage` | text | ✓ |  |  |
| 12 | `computed_at` | timestamptz | · |  | now() |

#### `helimedscom.reporting_campaign_stage_map`

Rows: **26** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `campaign_id` | integer | · | PK |  |
| 2 | `campaign_name` | text | · |  |  |
| 3 | `stage` | text | · |  |  |
| 4 | `product` | text | ✓ |  |  |
| 5 | `mapping_source` | text | · |  |  |
| 6 | `last_seen_at` | timestamptz | · |  | now() |
| 7 | `created_at` | timestamptz | · |  | now() |

#### `helimedscom.reporting_daily_metrics`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `metric_date` | date | · | PK |  |
| 2 | `attribution_window` | text | · | PK |  |
| 3 | `campaign_id` | integer | · | PK |  |
| 4 | `channel` | text | · | PK |  |
| 5 | `sends` | integer | · |  |  |
| 6 | `opens` | integer | · |  |  |
| 7 | `clicks` | integer | · |  |  |
| 8 | `orders_attributed` | integer | · |  |  |
| 9 | `revenue_attributed` | numeric(12,2) | · |  |  |
| 10 | `computed_at` | timestamptz | · |  | now() |

#### `helimedscom.reporting_daily_order_totals`

Rows: **0** · Total: 8.0 KB (table 0 B, indexes 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `metric_date` | date | · | PK |  |
| 2 | `orders_total` | integer | · |  |  |
| 3 | `revenue_total` | numeric(12,2) | · |  |  |
| 4 | `computed_at` | timestamptz | · |  | now() |

#### `helimedscom.reporting_deliveries`

Rows: **17,780** · Total: 9.0 MB (table 5.1 MB, indexes 3.8 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `delivery_id` | text | · | PK |  |
| 2 | `customer_id` | text | ✓ |  |  |
| 3 | `recipient` | text | ✓ |  |  |
| 4 | `campaign_id` | integer | ✓ |  |  |
| 5 | `newsletter_id` | integer | ✓ |  |  |
| 6 | `channel` | text | · |  |  |
| 7 | `sent_at` | timestamptz | ✓ |  |  |
| 8 | `delivered_at` | timestamptz | ✓ |  |  |
| 9 | `opened_at` | timestamptz | ✓ |  |  |
| 10 | `clicked_at` | timestamptz | ✓ |  |  |
| 11 | `converted_at` | timestamptz | ✓ |  |  |
| 12 | `unsubscribed_at` | timestamptz | ✓ |  |  |
| 13 | `bounced_at` | timestamptz | ✓ |  |  |
| 14 | `failed_at` | timestamptz | ✓ |  |  |
| 15 | `ingested_at` | timestamptz | · |  | now() |
| 16 | `updated_at` | timestamptz | · |  | now() |

#### `helimedscom.reporting_ingestion_runs`

Rows: **2** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `run_id` | bigint | · | PK |  |
| 2 | `run_kind` | text | · |  |  |
| 3 | `started_at` | timestamptz | · |  | now() |
| 4 | `finished_at` | timestamptz | ✓ |  |  |
| 5 | `status` | text | · |  |  |
| 6 | `deliveries_pulled` | integer | ✓ |  |  |
| 7 | `orders_pulled` | integer | ✓ |  |  |
| 8 | `attributions_built` | integer | ✓ |  |  |
| 9 | `error_message` | text | ✓ |  |  |

#### `helimedscom.reporting_orders`

Rows: **0** · Total: 40.0 KB (table 0 B, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `order_event_id` | text | · | PK |  |
| 2 | `customer_id` | text | · |  |  |
| 3 | `email` | text | ✓ |  |  |
| 4 | `order_ts` | timestamptz | · |  |  |
| 5 | `order_total` | numeric(10,2) | ✓ |  |  |
| 6 | `is_refill_order` | boolean | ✓ |  |  |
| 7 | `is_first_time_order` | boolean | ✓ |  |  |
| 8 | `drug_name` | text | ✓ |  |  |
| 9 | `product_name` | text | ✓ |  |  |
| 10 | `treatment_type` | text | ✓ |  |  |
| 11 | `product` | text | ✓ |  |  |
| 12 | `ingested_at` | timestamptz | · |  | now() |

#### `helimedscom.transformed_customerio_campaign_details`

Rows: **18** · Total: 64.0 KB (table 16.0 KB, indexes 16.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `campaign_id` | integer | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `state` | text | ✓ |  |  |
| 4 | `active` | boolean | ✓ |  |  |
| 5 | `channels` | text | ✓ |  |  |
| 6 | `actions` | text | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `first_started` | timestamp | ✓ |  |  |
| 10 | `deduplicate_id` | text | ✓ |  |  |
| 11 | `trigger_segment_ids` | text | ✓ |  |  |
| 12 | `tags` | text | ✓ |  |  |

#### `helimedscom.transformed_customerio_newsletter_details`

Rows: **7** · Total: 16.0 KB (table 8.0 KB, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `newsletter_id` | integer | ✓ |  |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `tags` | text | ✓ |  |  |
| 4 | `type` | text | ✓ |  |  |
| 5 | `created` | timestamp | ✓ |  |  |
| 6 | `sent_at` | timestamp | ✓ |  |  |
| 7 | `updated` | timestamp | ✓ |  |  |
| 8 | `content_ids` | text | ✓ |  |  |
| 9 | `deduplicate_id` | text | ✓ |  |  |

#### `helimedscom.transformed_customerio_transactional_message_details`

Rows: **1** · Total: 16.0 KB (table 8.0 KB, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `transactional_message_id` | integer | ✓ |  |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `send_to_unsubscribed` | boolean | ✓ |  |  |
| 5 | `link_tracking` | boolean | ✓ |  |  |
| 6 | `open_tracking` | boolean | ✓ |  |  |
| 7 | `hide_message_body` | boolean | ✓ |  |  |
| 8 | `queue_drafts` | text | ✓ |  |  |
| 9 | `created_at` | timestamp | ✓ |  |  |
| 10 | `updated_at` | timestamp | ✓ |  |  |

---

### `wellrank`

*Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data)* — 30 tables · 4,735 rows · 8.2 MB

#### `wellrank.answer_citations`

Rows: **40** · Total: 64.0 KB (table 16.0 KB, indexes 16.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `answer_id` | uuid | · |  |  |
| 3 | `url` | text | · |  |  |
| 4 | `domain` | text | · |  |  |
| 5 | `title` | text | ✓ |  |  |
| 6 | `source_type` | text | · |  | 'third_party'::text |
| 7 | `position` | integer | · |  | 0 |

#### `wellrank.answer_mentions`

Rows: **4** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `answer_id` | uuid | · |  |  |
| 3 | `entity_id` | uuid | · |  |  |
| 4 | `rank` | integer | · |  |  |
| 5 | `matched_alias` | text | · |  |  |

#### `wellrank.answers`

Rows: **6** · Total: 48.0 KB (table 8.0 KB, indexes 16.0 KB, toast 24.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `run_id` | uuid | · |  |  |
| 3 | `prompt_id` | uuid | · |  |  |
| 4 | `engine` | text | · |  |  |
| 5 | `answer_text` | text | · |  |  |
| 6 | `answered_at` | timestamptz | · |  | now() |

#### `wellrank.api_tokens`

Rows: **1** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `workspace_id` | uuid | · |  |  |
| 3 | `name` | text | · |  |  |
| 4 | `token_hash` | text | · |  |  |
| 5 | `scopes` | jsonb | · |  | '[]'::jsonb |
| 6 | `created_by` | uuid | ✓ |  |  |
| 7 | `last_used_at` | timestamptz | ✓ |  |  |
| 8 | `revoked_at` | timestamptz | ✓ |  |  |
| 9 | `created_at` | timestamptz | · |  | now() |

#### `wellrank.approved_claims`

Rows: **1** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `brand_id` | uuid | · |  |  |
| 3 | `claim_text` | text | · |  |  |
| 4 | `claim_class` | text | · |  | 'both'::text |
| 5 | `substantiation_url` | text | ✓ |  |  |
| 6 | `status` | text | · |  | 'active'::text |
| 7 | `created_at` | timestamptz | · |  | now() |

#### `wellrank.article_versions`

Rows: **9** · Total: 304 KB (table 8.0 KB, indexes 32.0 KB, toast 264 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `article_id` | uuid | · |  |  |
| 3 | `number` | integer | · |  |  |
| 4 | `body` | jsonb | · |  |  |
| 5 | `body_text` | text | ✓ |  |  |
| 6 | `word_count` | integer | · |  | 0 |
| 7 | `author_type` | text | · |  |  |
| 8 | `author_id` | text | · |  |  |
| 9 | `created_at` | timestamptz | · |  | now() |
| 10 | `updated_at` | timestamptz | · |  | now() |

#### `wellrank.articles`

Rows: **4** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `brand_id` | uuid | · |  |  |
| 3 | `title` | text | · |  |  |
| 4 | `slug` | text | · |  |  |
| 5 | `status` | text | · |  | 'queued'::text |
| 6 | `resume_status` | text | ✓ |  |  |
| 7 | `class` | text | · |  | 'unbranded'::text |
| 8 | `mode` | text | · |  | 'create'::text |
| 9 | `assignee_id` | uuid | ✓ |  |  |
| 10 | `due_at` | timestamptz | ✓ |  |  |
| 11 | `status_changed_at` | timestamptz | · |  | now() |
| 12 | `created_at` | timestamptz | · |  | now() |
| 13 | `updated_at` | timestamptz | · |  | now() |

#### `wellrank.audit_log`

Rows: **1,772** · Total: 376 KB (table 248 KB, indexes 88.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `workspace_id` | uuid | ✓ |  |  |
| 3 | `brand_id` | uuid | ✓ |  |  |
| 4 | `actor_type` | text | · |  |  |
| 5 | `actor_id` | text | · |  |  |
| 6 | `action` | text | · |  |  |
| 7 | `subject_type` | text | · |  |  |
| 8 | `subject_id` | text | · |  |  |
| 9 | `meta` | jsonb | ✓ |  |  |
| 10 | `created_at` | timestamptz | · |  | now() |

#### `wellrank.brand_entities`

Rows: **5** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `brand_id` | uuid | · |  |  |
| 3 | `name` | text | · |  |  |
| 4 | `entity_type` | text | · |  | 'competitor'::text |
| 5 | `aliases` | jsonb | · |  | '[]'::jsonb |
| 6 | `domains` | jsonb | · |  | '[]'::jsonb |
| 7 | `created_at` | timestamptz | · |  | now() |

#### `wellrank.brands`

Rows: **1** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `workspace_id` | uuid | · |  |  |
| 3 | `name` | text | · |  |  |
| 4 | `domain` | text | · |  |  |
| 5 | `cms_type` | text | · |  | 'none'::text |
| 6 | `markets` | jsonb | · |  | '[]'::jsonb |
| 7 | `brand_kit` | jsonb | ✓ |  |  |
| 8 | `status` | text | · |  | 'active'::text |
| 9 | `created_at` | timestamptz | · |  | now() |

#### `wellrank.briefs`

Rows: **3** · Total: 64.0 KB (table 8.0 KB, indexes 32.0 KB, toast 24.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `article_id` | uuid | · |  |  |
| 3 | `audience` | text | ✓ |  |  |
| 4 | `intent` | text | ✓ |  |  |
| 5 | `target_keyword` | text | ✓ |  |  |
| 6 | `outline` | jsonb | · |  | '[]'::jsonb |
| 7 | `notes` | text | ✓ |  |  |
| 8 | `claims_notes` | text | ✓ |  |  |
| 9 | `created_at` | timestamptz | · |  | now() |
| 10 | `updated_at` | timestamptz | · |  | now() |
| 11 | `playbook_applied` | jsonb | · |  | '[]'::jsonb |

#### `wellrank.compliance_profiles`

Rows: **1** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `brand_id` | uuid | · |  |  |
| 3 | `product_type` | text | · |  | 'rx'::text |
| 4 | `prohibited_phrases` | jsonb | · |  | '[]'::jsonb |
| 5 | `required_disclaimers` | text | ✓ |  |  |
| 6 | `isi_text` | text | ✓ |  |  |
| 7 | `medical_review_unbranded` | text | · |  | 'required'::text |
| 8 | `medical_review_branded` | text | · |  | 'required'::text |
| 9 | `created_at` | timestamptz | · |  | now() |
| 10 | `updated_at` | timestamptz | · |  | now() |

#### `wellrank.crawls`

Rows: **2** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `brand_id` | uuid | · |  |  |
| 3 | `status` | text | · |  | 'queued'::text |
| 4 | `pages_found` | integer | · |  | 0 |
| 5 | `pages_crawled` | integer | · |  | 0 |
| 6 | `error` | text | ✓ |  |  |
| 7 | `started_at` | timestamptz | ✓ |  |  |
| 8 | `finished_at` | timestamptz | ✓ |  |  |
| 9 | `created_at` | timestamptz | · |  | now() |

#### `wellrank.design_assets`

Rows: **1** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `spec_id` | uuid | · |  |  |
| 3 | `slot` | text | · |  |  |
| 4 | `filename` | text | · |  |  |
| 5 | `mime` | text | · |  |  |
| 6 | `size_bytes` | integer | · |  |  |
| 7 | `data` | bytea | · |  |  |
| 8 | `uploader_type` | text | · |  |  |
| 9 | `uploader_id` | text | · |  |  |
| 10 | `inserted_into_draft` | text | · |  | 'no'::text |
| 11 | `created_at` | timestamptz | · |  | now() |

#### `wellrank.design_specs`

Rows: **1** · Total: 64.0 KB (table 8.0 KB, indexes 32.0 KB, toast 24.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `article_id` | uuid | · |  |  |
| 3 | `version_number` | integer | · |  |  |
| 4 | `spec` | jsonb | · |  |  |
| 5 | `status` | text | · |  | 'draft'::text |
| 6 | `share_token` | uuid | · |  | gen_random_uuid() |
| 7 | `created_at` | timestamptz | · |  | now() |
| 8 | `updated_at` | timestamptz | · |  | now() |

#### `wellrank.geo_prompts`

Rows: **6** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `brand_id` | uuid | · |  |  |
| 3 | `text` | text | · |  |  |
| 4 | `intent` | text | · |  | 'informational'::text |
| 5 | `class` | text | · |  | 'unbranded'::text |
| 6 | `active` | text | · |  | 'yes'::text |
| 7 | `created_at` | timestamptz | · |  | now() |

#### `wellrank.integrations`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `brand_id` | uuid | · |  |  |
| 3 | `provider` | text | · |  |  |
| 4 | `config` | jsonb | · |  | '{}'::jsonb |
| 5 | `status` | text | · |  | 'connected'::text |
| 6 | `created_at` | timestamptz | · |  | now() |
| 7 | `updated_at` | timestamptz | · |  | now() |

#### `wellrank.internal_links`

Rows: **7** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `article_id` | uuid | · |  |  |
| 3 | `direction` | text | · |  |  |
| 4 | `target_page_id` | uuid | · |  |  |
| 5 | `anchor_text` | text | · |  |  |
| 6 | `position_hint` | text | ✓ |  |  |
| 7 | `reason` | text | ✓ |  |  |
| 8 | `status` | text | · |  | 'suggested'::text |
| 9 | `created_at` | timestamptz | · |  | now() |

#### `wellrank.learnings`

Rows: **4** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `brand_id` | uuid | · |  |  |
| 3 | `article_id` | uuid | ✓ |  |  |
| 4 | `tag` | text | · |  | 'other'::text |
| 5 | `statement` | text | · |  |  |
| 6 | `evidence` | jsonb | ✓ |  |  |
| 7 | `confidence` | text | · |  | 'medium'::text |
| 8 | `status` | text | · |  | 'candidate'::text |
| 9 | `applied_count` | integer | · |  | 0 |
| 10 | `created_at` | timestamptz | · |  | now() |
| 11 | `updated_at` | timestamptz | · |  | now() |

#### `wellrank.memberships`

Rows: **1** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `user_id` | uuid | · | PK |  |
| 2 | `workspace_id` | uuid | · | PK |  |
| 3 | `role` | text | · |  |  |
| 4 | `created_at` | timestamptz | · |  | now() |

#### `wellrank.panel_runs`

Rows: **1** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `brand_id` | uuid | · |  |  |
| 3 | `status` | text | · |  | 'queued'::text |
| 4 | `trigger` | text | · |  | 'manual'::text |
| 5 | `engines` | jsonb | · |  | '[]'::jsonb |
| 6 | `prompts_planned` | integer | · |  | 0 |
| 7 | `answers_collected` | integer | · |  | 0 |
| 8 | `error` | text | ✓ |  |  |
| 9 | `started_at` | timestamptz | ✓ |  |  |
| 10 | `finished_at` | timestamptz | ✓ |  |  |
| 11 | `created_at` | timestamptz | · |  | now() |

#### `wellrank.perf_snapshots`

Rows: **1** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `article_id` | uuid | · |  |  |
| 3 | `serp` | jsonb | ✓ |  |  |
| 4 | `geo` | jsonb | ✓ |  |  |
| 5 | `notes` | text | ✓ |  |  |
| 6 | `captured_at` | timestamptz | · |  | now() |

#### `wellrank.publish_records`

Rows: **2** · Total: 88.0 KB (table 8.0 KB, indexes 16.0 KB, toast 64.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `article_id` | uuid | · |  |  |
| 3 | `version_number` | integer | · |  |  |
| 4 | `cms` | text | · |  |  |
| 5 | `remote_id` | text | ✓ |  |  |
| 6 | `live_url` | text | · |  |  |
| 7 | `slug` | text | · |  |  |
| 8 | `html` | text | · |  |  |
| 9 | `jsonld` | jsonb | · |  | '[]'::jsonb |
| 10 | `verify_status` | text | · |  | 'pending'::text |
| 11 | `verify_results` | jsonb | · |  | '[]'::jsonb |
| 12 | `index_note` | text | ✓ |  |  |
| 13 | `published_at` | timestamptz | · |  | now() |

#### `wellrank.reviews`

Rows: **23** · Total: 80.0 KB (table 32.0 KB, indexes 16.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `article_id` | uuid | · |  |  |
| 3 | `version_id` | uuid | · |  |  |
| 4 | `version_number` | integer | · |  |  |
| 5 | `kind` | text | · |  |  |
| 6 | `status` | text | · |  |  |
| 7 | `score` | integer | ✓ |  |  |
| 8 | `findings` | jsonb | · |  | '[]'::jsonb |
| 9 | `note` | text | ✓ |  |  |
| 10 | `reviewer_id` | uuid | ✓ |  |  |
| 11 | `reviewer_name` | text | ✓ |  |  |
| 12 | `signed_at` | timestamptz | ✓ |  |  |
| 13 | `signature_hash` | text | ✓ |  |  |
| 14 | `created_at` | timestamptz | · |  | now() |

#### `wellrank.site_links`

Rows: **2,619** · Total: 856 KB (table 592 KB, indexes 224 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `brand_id` | uuid | · |  |  |
| 3 | `from_page_id` | uuid | · |  |  |
| 4 | `to_page_id` | uuid | · |  |  |
| 5 | `anchor` | text | ✓ |  |  |

#### `wellrank.site_pages`

Rows: **202** · Total: 5.6 MB (table 336 KB, indexes 2.8 MB, toast 2.5 MB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `brand_id` | uuid | · |  |  |
| 3 | `url` | text | · |  |  |
| 4 | `path` | text | · |  |  |
| 5 | `title` | text | ✓ |  |  |
| 6 | `meta_description` | text | ✓ |  |  |
| 7 | `h1` | text | ✓ |  |  |
| 8 | `headings` | jsonb | · |  | '[]'::jsonb |
| 9 | `body_text` | text | ✓ |  |  |
| 10 | `word_count` | integer | · |  | 0 |
| 11 | `page_type` | text | · |  | 'other'::text |
| 12 | `canonical` | text | ✓ |  |  |
| 13 | `http_status` | integer | ✓ |  |  |
| 14 | `status` | text | · |  | 'live'::text |
| 15 | `inlink_count` | integer | · |  | 0 |
| 16 | `outlink_count` | integer | · |  | 0 |
| 17 | `embedding` | vector | ✓ |  |  |
| 18 | `last_crawled_at` | timestamptz | ✓ |  |  |
| 19 | `created_at` | timestamptz | · |  | now() |

#### `wellrank.source_citations`

Rows: **8** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `article_id` | uuid | · |  |  |
| 3 | `position` | integer | · |  |  |
| 4 | `claim_text` | text | · |  |  |
| 5 | `url` | text | · |  |  |
| 6 | `title` | text | ✓ |  |  |
| 7 | `publisher` | text | ✓ |  |  |
| 8 | `pub_year` | integer | ✓ |  |  |
| 9 | `source_kind` | text | · |  | 'other'::text |
| 10 | `identifiers` | jsonb | ✓ |  |  |
| 11 | `verify_status` | text | · |  | 'unverified'::text |
| 12 | `claim_match` | text | · |  | 'unchecked'::text |
| 13 | `match_note` | text | ✓ |  |  |
| 14 | `last_verified_at` | timestamptz | ✓ |  |  |
| 15 | `created_at` | timestamptz | · |  | now() |
| 16 | `updated_at` | timestamptz | · |  | now() |

#### `wellrank.topics`

Rows: **8** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `brand_id` | uuid | · |  |  |
| 3 | `title` | text | · |  |  |
| 4 | `keyword` | text | ✓ |  |  |
| 5 | `angle` | text | ✓ |  |  |
| 6 | `cluster` | text | ✓ |  |  |
| 7 | `class` | text | · |  | 'unbranded'::text |
| 8 | `status` | text | · |  | 'suggested'::text |
| 9 | `source` | text | · |  | 'engine'::text |
| 10 | `opportunity_score` | integer | · |  | 0 |
| 11 | `score_inputs` | jsonb | ✓ |  |  |
| 12 | `volume` | integer | ✓ |  |  |
| 13 | `difficulty` | integer | ✓ |  |  |
| 14 | `rejected_reason` | text | ✓ |  |  |
| 15 | `article_id` | uuid | ✓ |  |  |
| 16 | `created_at` | timestamptz | · |  | now() |
| 17 | `updated_at` | timestamptz | · |  | now() |

#### `wellrank.users`

Rows: **1** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `email` | text | · |  |  |
| 3 | `name` | text | · |  |  |
| 4 | `password_hash` | text | · |  |  |
| 5 | `created_at` | timestamptz | · |  | now() |

#### `wellrank.workspaces`

Rows: **1** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | uuid | · | PK | gen_random_uuid() |
| 2 | `name` | text | · |  |  |
| 3 | `type` | text | · |  | 'brand'::text |
| 4 | `plan` | text | · |  | 'trial'::text |
| 5 | `billing_state` | text | · |  | 'trialing'::text |
| 6 | `created_at` | timestamptz | · |  | now() |

---

### `mightyquinnsbbqcom`

*Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data)* — 13 tables · 11,057 rows · 6.5 MB

#### `mightyquinnsbbqcom.event_attributes`

Rows: **1** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('mightyquinnsbbqcom.event_att… |
| 2 | `attribute_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  | 'manual'::text |
| 5 | `active` | boolean | · |  | true |
| 6 | `event_name` | text | · |  |  |
| 7 | `created_at` | timestamptz | · |  | CURRENT_TIMESTAMP |
| 8 | `updated_at` | timestamptz | · |  | CURRENT_TIMESTAMP |

#### `mightyquinnsbbqcom.events_catalog`

Rows: **1** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('mightyquinnsbbqcom.events_ca… |
| 2 | `event_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  | 'manual'::text |
| 5 | `active` | boolean | · |  | true |
| 6 | `created_at` | timestamptz | · |  | CURRENT_TIMESTAMP |
| 7 | `updated_at` | timestamptz | · |  | CURRENT_TIMESTAMP |

#### `mightyquinnsbbqcom.reporting_attributions`

Rows: **0** · Total: 40.0 KB (table 0 B, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `order_event_id` | text | · | PK |  |
| 2 | `attribution_window` | text | · | PK |  |
| 3 | `attributed` | boolean | · |  |  |
| 4 | `touch_delivery_id` | text | ✓ |  |  |
| 5 | `touch_type` | text | ✓ |  |  |
| 6 | `touch_at` | timestamptz | ✓ |  |  |
| 7 | `touch_campaign_id` | integer | ✓ |  |  |
| 8 | `touch_channel` | text | ✓ |  |  |
| 9 | `order_ts` | timestamptz | · |  |  |
| 10 | `order_total` | numeric(10,2) | ✓ |  |  |
| 11 | `outcome_stage` | text | ✓ |  |  |
| 12 | `computed_at` | timestamptz | · |  | now() |

#### `mightyquinnsbbqcom.reporting_campaign_stage_map`

Rows: **65** · Total: 72.0 KB (table 16.0 KB, indexes 16.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `campaign_id` | integer | · | PK |  |
| 2 | `campaign_name` | text | · |  |  |
| 3 | `stage` | text | · |  |  |
| 4 | `product` | text | ✓ |  |  |
| 5 | `mapping_source` | text | · |  |  |
| 6 | `last_seen_at` | timestamptz | · |  | now() |
| 7 | `created_at` | timestamptz | · |  | now() |

#### `mightyquinnsbbqcom.reporting_daily_metrics`

Rows: **0** · Total: 24.0 KB (table 0 B, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `metric_date` | date | · | PK |  |
| 2 | `attribution_window` | text | · | PK |  |
| 3 | `campaign_id` | integer | · | PK |  |
| 4 | `channel` | text | · | PK |  |
| 5 | `sends` | integer | · |  |  |
| 6 | `opens` | integer | · |  |  |
| 7 | `clicks` | integer | · |  |  |
| 8 | `orders_attributed` | integer | · |  |  |
| 9 | `revenue_attributed` | numeric(12,2) | · |  |  |
| 10 | `computed_at` | timestamptz | · |  | now() |

#### `mightyquinnsbbqcom.reporting_daily_order_totals`

Rows: **0** · Total: 8.0 KB (table 0 B, indexes 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `metric_date` | date | · | PK |  |
| 2 | `orders_total` | integer | · |  |  |
| 3 | `revenue_total` | numeric(12,2) | · |  |  |
| 4 | `computed_at` | timestamptz | · |  | now() |

#### `mightyquinnsbbqcom.reporting_deliveries`

Rows: **10,825** · Total: 6.0 MB (table 3.2 MB, indexes 2.8 MB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `delivery_id` | text | · | PK |  |
| 2 | `customer_id` | text | ✓ |  |  |
| 3 | `recipient` | text | ✓ |  |  |
| 4 | `campaign_id` | integer | ✓ |  |  |
| 5 | `newsletter_id` | integer | ✓ |  |  |
| 6 | `channel` | text | · |  |  |
| 7 | `sent_at` | timestamptz | ✓ |  |  |
| 8 | `delivered_at` | timestamptz | ✓ |  |  |
| 9 | `opened_at` | timestamptz | ✓ |  |  |
| 10 | `clicked_at` | timestamptz | ✓ |  |  |
| 11 | `converted_at` | timestamptz | ✓ |  |  |
| 12 | `unsubscribed_at` | timestamptz | ✓ |  |  |
| 13 | `bounced_at` | timestamptz | ✓ |  |  |
| 14 | `failed_at` | timestamptz | ✓ |  |  |
| 15 | `ingested_at` | timestamptz | · |  | now() |
| 16 | `updated_at` | timestamptz | · |  | now() |

#### `mightyquinnsbbqcom.reporting_ingestion_runs`

Rows: **4** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `run_id` | bigint | · | PK |  |
| 2 | `run_kind` | text | · |  |  |
| 3 | `started_at` | timestamptz | · |  | now() |
| 4 | `finished_at` | timestamptz | ✓ |  |  |
| 5 | `status` | text | · |  |  |
| 6 | `deliveries_pulled` | integer | ✓ |  |  |
| 7 | `orders_pulled` | integer | ✓ |  |  |
| 8 | `attributions_built` | integer | ✓ |  |  |
| 9 | `error_message` | text | ✓ |  |  |

#### `mightyquinnsbbqcom.reporting_orders`

Rows: **0** · Total: 40.0 KB (table 0 B, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `order_event_id` | text | · | PK |  |
| 2 | `customer_id` | text | · |  |  |
| 3 | `email` | text | ✓ |  |  |
| 4 | `order_ts` | timestamptz | · |  |  |
| 5 | `order_total` | numeric(10,2) | ✓ |  |  |
| 6 | `is_refill_order` | boolean | ✓ |  |  |
| 7 | `is_first_time_order` | boolean | ✓ |  |  |
| 8 | `drug_name` | text | ✓ |  |  |
| 9 | `product_name` | text | ✓ |  |  |
| 10 | `treatment_type` | text | ✓ |  |  |
| 11 | `product` | text | ✓ |  |  |
| 12 | `ingested_at` | timestamptz | · |  | now() |

#### `mightyquinnsbbqcom.transformed_customerio_campaign_details`

Rows: **63** · Total: 72.0 KB (table 24.0 KB, indexes 16.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `campaign_id` | integer | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `state` | text | ✓ |  |  |
| 4 | `active` | boolean | ✓ |  |  |
| 5 | `channels` | text | ✓ |  |  |
| 6 | `actions` | text | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `first_started` | timestamp | ✓ |  |  |
| 10 | `deduplicate_id` | text | ✓ |  |  |
| 11 | `trigger_segment_ids` | text | ✓ |  |  |
| 12 | `tags` | text | ✓ |  |  |

#### `mightyquinnsbbqcom.transformed_customerio_newsletter_details`

Rows: **29** · Total: 16.0 KB (table 8.0 KB, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `newsletter_id` | integer | ✓ |  |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `tags` | text | ✓ |  |  |
| 4 | `type` | text | ✓ |  |  |
| 5 | `created` | timestamp | ✓ |  |  |
| 6 | `sent_at` | timestamp | ✓ |  |  |
| 7 | `updated` | timestamp | ✓ |  |  |
| 8 | `content_ids` | text | ✓ |  |  |
| 9 | `deduplicate_id` | text | ✓ |  |  |

#### `mightyquinnsbbqcom.transformed_customerio_transactional_message_details`

Rows: **1** · Total: 16.0 KB (table 8.0 KB, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `transactional_message_id` | integer | ✓ |  |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `send_to_unsubscribed` | boolean | ✓ |  |  |
| 5 | `link_tracking` | boolean | ✓ |  |  |
| 6 | `open_tracking` | boolean | ✓ |  |  |
| 7 | `hide_message_body` | boolean | ✓ |  |  |
| 8 | `queue_drafts` | text | ✓ |  |  |
| 9 | `created_at` | timestamp | ✓ |  |  |
| 10 | `updated_at` | timestamp | ✓ |  |  |

#### `mightyquinnsbbqcom.user_properties`

Rows: **68** · Total: 80.0 KB (table 16.0 KB, indexes 32.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('mightyquinnsbbqcom.user_prop… |
| 2 | `property_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  | 'manual'::text |
| 5 | `active` | boolean | · |  | true |
| 6 | `created_at` | timestamptz | · |  | CURRENT_TIMESTAMP |
| 7 | `updated_at` | timestamptz | · |  | CURRENT_TIMESTAMP |

---

### `hellomaviecom`

*Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data)* — 5 tables · 1,455 rows · 1.0 MB

#### `hellomaviecom.reporting_campaign_stage_map`

Rows: **30** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `campaign_id` | integer | · | PK |  |
| 2 | `campaign_name` | text | · |  |  |
| 3 | `stage` | text | · |  |  |
| 4 | `product` | text | ✓ |  |  |
| 5 | `mapping_source` | text | · |  |  |
| 6 | `last_seen_at` | timestamptz | · |  | now() |
| 7 | `created_at` | timestamptz | · |  | now() |

#### `hellomaviecom.reporting_deliveries`

Rows: **1,392** · Total: 928 KB (table 448 KB, indexes 440 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `delivery_id` | text | · | PK |  |
| 2 | `customer_id` | text | ✓ |  |  |
| 3 | `recipient` | text | ✓ |  |  |
| 4 | `campaign_id` | integer | ✓ |  |  |
| 5 | `newsletter_id` | integer | ✓ |  |  |
| 6 | `channel` | text | · |  |  |
| 7 | `sent_at` | timestamptz | ✓ |  |  |
| 8 | `delivered_at` | timestamptz | ✓ |  |  |
| 9 | `opened_at` | timestamptz | ✓ |  |  |
| 10 | `clicked_at` | timestamptz | ✓ |  |  |
| 11 | `converted_at` | timestamptz | ✓ |  |  |
| 12 | `unsubscribed_at` | timestamptz | ✓ |  |  |
| 13 | `bounced_at` | timestamptz | ✓ |  |  |
| 14 | `failed_at` | timestamptz | ✓ |  |  |
| 15 | `ingested_at` | timestamptz | · |  | now() |
| 16 | `updated_at` | timestamptz | · |  | now() |

#### `hellomaviecom.transformed_customerio_campaign_details`

Rows: **28** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `campaign_id` | integer | · | PK |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `state` | text | ✓ |  |  |
| 4 | `active` | boolean | ✓ |  |  |
| 5 | `channels` | text | ✓ |  |  |
| 6 | `actions` | text | ✓ |  |  |
| 7 | `created_at` | timestamp | ✓ |  |  |
| 8 | `updated_at` | timestamp | ✓ |  |  |
| 9 | `first_started` | timestamp | ✓ |  |  |
| 10 | `deduplicate_id` | text | ✓ |  |  |
| 11 | `trigger_segment_ids` | text | ✓ |  |  |
| 12 | `tags` | text | ✓ |  |  |

#### `hellomaviecom.transformed_customerio_newsletter_details`

Rows: **4** · Total: 16.0 KB (table 8.0 KB, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `newsletter_id` | integer | ✓ |  |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `tags` | text | ✓ |  |  |
| 4 | `type` | text | ✓ |  |  |
| 5 | `created` | timestamp | ✓ |  |  |
| 6 | `sent_at` | timestamp | ✓ |  |  |
| 7 | `updated` | timestamp | ✓ |  |  |
| 8 | `content_ids` | text | ✓ |  |  |
| 9 | `deduplicate_id` | text | ✓ |  |  |

#### `hellomaviecom.transformed_customerio_transactional_message_details`

Rows: **1** · Total: 16.0 KB (table 8.0 KB, indexes 0 B, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `transactional_message_id` | integer | ✓ |  |  |
| 2 | `name` | text | ✓ |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `send_to_unsubscribed` | boolean | ✓ |  |  |
| 5 | `link_tracking` | boolean | ✓ |  |  |
| 6 | `open_tracking` | boolean | ✓ |  |  |
| 7 | `hide_message_body` | boolean | ✓ |  |  |
| 8 | `queue_drafts` | text | ✓ |  |  |
| 9 | `created_at` | timestamp | ✓ |  |  |
| 10 | `updated_at` | timestamp | ✓ |  |  |

---

### `fsale`

*Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data)* — 6 tables · 168 rows · 304 KB

#### `fsale.customer_journey_web_runs`

Rows: **1** · Total: 32.0 KB (table 8.0 KB, indexes 16.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `run_id` | text | · | PK |  |
| 2 | `run_type` | text | · | PK | 'post-onboarding'::text |
| 3 | `website_id` | uuid | · |  |  |
| 4 | `run_started_at` | timestamptz | ✓ |  | now() |
| 5 | `run_completed_at` | timestamptz | ✓ |  |  |
| 6 | `run_status` | text | · |  |  |
| 7 | `azure_blob_link` | text | ✓ |  |  |
| 8 | `agent_graph_blob_link` | text | ✓ |  |  |
| 9 | `phase_status` | text | ✓ |  | 'initiating'::text |
| 10 | `created_at` | timestamptz | ✓ |  | now() |
| 11 | `updated_at` | timestamptz | ✓ |  | now() |

#### `fsale.customer_journey_web_screens`

Rows: **0** · Total: 16.0 KB (table 0 B, indexes 8.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `run_id` | text | · | PK |  |
| 2 | `run_type` | text | · | PK | 'post-onboarding'::text |
| 3 | `screen_id` | text | · | PK |  |
| 4 | `screen_name` | text | ✓ |  |  |
| 5 | `website_id` | uuid | · |  |  |
| 6 | `domain` | text | ✓ |  |  |
| 7 | `actions` | jsonb | ✓ |  | '[]'::jsonb |
| 8 | `incomings` | jsonb | ✓ |  | '[]'::jsonb |
| 9 | `outgoings` | jsonb | ✓ |  | '[]'::jsonb |
| 10 | `inputs` | jsonb | ✓ |  | '[]'::jsonb |
| 11 | `screenshot_path` | text | ✓ |  |  |
| 12 | `created_at` | timestamptz | ✓ |  | now() |
| 13 | `updated_at` | timestamptz | ✓ |  | now() |

#### `fsale.customer_journey_websites`

Rows: **1** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `website_id` | uuid | · | PK | gen_random_uuid() |
| 2 | `domain` | text | · |  |  |
| 3 | `org_id` | bigint | · |  |  |
| 4 | `website_url` | text | ✓ |  |  |
| 5 | `created_at` | timestamptz | ✓ |  | now() |
| 6 | `updated_at` | timestamptz | ✓ |  | now() |

#### `fsale.event_attributes`

Rows: **92** · Total: 80.0 KB (table 16.0 KB, indexes 32.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('fsale.event_attributes_id_se… |
| 2 | `attribute_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  | 'manual'::text |
| 5 | `active` | boolean | · |  | true |
| 6 | `event_name` | text | · |  |  |
| 7 | `created_at` | timestamptz | · |  | CURRENT_TIMESTAMP |
| 8 | `updated_at` | timestamptz | · |  | CURRENT_TIMESTAMP |

#### `fsale.events_catalog`

Rows: **11** · Total: 48.0 KB (table 8.0 KB, indexes 32.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('fsale.events_catalog_id_seq'… |
| 2 | `event_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  | 'manual'::text |
| 5 | `active` | boolean | · |  | true |
| 6 | `created_at` | timestamptz | · |  | CURRENT_TIMESTAMP |
| 7 | `updated_at` | timestamptz | · |  | CURRENT_TIMESTAMP |

#### `fsale.user_properties`

Rows: **63** · Total: 80.0 KB (table 16.0 KB, indexes 32.0 KB, toast 32.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | integer | · | PK | nextval('fsale.user_properties_id_seq… |
| 2 | `property_name` | text | · |  |  |
| 3 | `description` | text | ✓ |  |  |
| 4 | `source` | text | · |  | 'manual'::text |
| 5 | `active` | boolean | · |  | true |
| 6 | `created_at` | timestamptz | · |  | CURRENT_TIMESTAMP |
| 7 | `updated_at` | timestamptz | · |  | CURRENT_TIMESTAMP |

---

### `swipehealthai`

*Client data warehouse (connector-ingested Braze / Mixpanel / Customer.io data)* — 2 tables · 18 rows · 112 KB

#### `swipehealthai.reporting_campaign_stage_map`

Rows: **18** · Total: 64.0 KB (table 8.0 KB, indexes 16.0 KB, toast 40.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `campaign_id` | integer | · | PK |  |
| 2 | `campaign_name` | text | · |  |  |
| 3 | `stage` | text | · |  |  |
| 4 | `product` | text | ✓ |  |  |
| 5 | `mapping_source` | text | · |  |  |
| 6 | `last_seen_at` | timestamptz | · |  | now() |
| 7 | `created_at` | timestamptz | · |  | now() |

#### `swipehealthai.reporting_deliveries`

Rows: **0** · Total: 48.0 KB (table 0 B, indexes 40.0 KB, toast 8.0 KB)

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `delivery_id` | text | · | PK |  |
| 2 | `customer_id` | text | ✓ |  |  |
| 3 | `recipient` | text | ✓ |  |  |
| 4 | `campaign_id` | integer | ✓ |  |  |
| 5 | `newsletter_id` | integer | ✓ |  |  |
| 6 | `channel` | text | · |  |  |
| 7 | `sent_at` | timestamptz | ✓ |  |  |
| 8 | `delivered_at` | timestamptz | ✓ |  |  |
| 9 | `opened_at` | timestamptz | ✓ |  |  |
| 10 | `clicked_at` | timestamptz | ✓ |  |  |
| 11 | `converted_at` | timestamptz | ✓ |  |  |
| 12 | `unsubscribed_at` | timestamptz | ✓ |  |  |
| 13 | `bounced_at` | timestamptz | ✓ |  |  |
| 14 | `failed_at` | timestamptz | ✓ |  |  |
| 15 | `ingested_at` | timestamptz | · |  | now() |
| 16 | `updated_at` | timestamptz | · |  | now() |

---

## Application datastore (app-owned, separate from Sonic prod — ADR-0001)

> **Source:** `APP_DATABASE_URL` — a distinct PostgreSQL database from the Sonic prod instance
> introspected above. Configured via `app/db/connection.py`; schema applied and tracked by
> `python -m app.db.migrate` (`app/db/migrations/*.sql`, recorded in `schema_migrations`).
> Constitution rule 6 / R12: no code path on this datastore ever reads from or writes to Sonic
> prod — the two are never joined in the same connection.

**Scope note (added by ticket AF2, specs/002-azure-live-cost-source; extended by BF2,
specs/003-daily-granularity-and-llm-vendor-split):** `azure_cost_line`, `cost_fact`, `job_run`,
`unattributed_llm`, and `llm_model_cost_line` are documented below — BF2 backfilled the first four
(previously undocumented — a pre-existing gap against constitution rule 1, flagged by AF2 as a
follow-up for the architect to schedule, not introduced by either ticket) as part of updating them
for migration `0012_daily_grain_and_llm_vendor_model.sql`, and added the fifth (new). The remaining
app-owned tables (`manual_bill_total`, `allocation_rule`, `org_warehouse_map`, plus the runner's own
`schema_migrations`) are still not documented here — untouched by BF2's migration, so still out of
its scope; remains a follow-up for whoever next touches them.

**T1 (specs/004-gap-vendor-cost-sources, `app/db/migrations/0015_gap_vendor_slices_and_vendor_
usage.sql`) note, not a full backfill:** `manual_bill_total`'s auto-named
`manual_bill_total_vendor_slice_check` (from `0001_manual_bill_total.sql`) was widened by `0015` to
`vendor_slice IN ('fathom', 'notion', 'hubspot', 'customer_io')` — `customer_io` (ADR-0038 §3) is a
fourth `vendor_saas` slice riding the existing manual-bill mechanism. `manual_bill_total_vendor_
slice_matches_cost_type` (`(cost_type = 'vendor_saas') = (vendor_slice IS NOT NULL)`) and the
month-start CHECK are UNCHANGED by `0015` — `customer_io` already satisfies both. `allocation_rule`
(0005) and `internal_org_cost_fact` (0014, documented in its own migration's era) are deliberately
NOT widened by `0015` (plan.md's lockstep table) — full documentation of `manual_bill_total` itself
remains the pre-existing follow-up noted above, unchanged by this ticket.

### `cost_fact`

Added by `app/db/migrations/0003_cost_fact.sql` (T5); grain and vendor_slice domain generalized by
`app/db/migrations/0012_daily_grain_and_llm_vendor_model.sql` (BF2, traces R1/R7/R8/R14 — spec 003;
plan.md Data Model Changes; ADR-0031 §1/§2/§7, ADR-0033 §1/§4); `cost_type`/`vendor_slice` domains
widened again by `app/db/migrations/0015_gap_vendor_slices_and_vendor_usage.sql` (T1, specs/
004-gap-vendor-cost-sources, traces R2/R4/R6/R7/R9/R13; plan.md Data Model Changes; ADR-0037 §4,
ADR-0038 §3) to admit a new `vendor_usage` cost_type (Parallel.ai + E2B usage×rate, day-grain, no
manual bill/proxy share) and three new vendor_slice values (`customer_io` — a fourth `vendor_saas`
slice; `parallel_ai`/`e2b` — the two `vendor_usage` slices). The computed-or-blocked truth,
one row per org x cost_type x vendor_slice x period. Written by `app/persistence/cost_fact.py`'s
`upsert_cost_facts` (the SOLE writer, ADR-0011) via `app/persistence/records.py::CostFactRecord`,
which mirrors every CHECK below as a Python-side second line of defense.

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('cost_fact_id_seq'::regclass) |
| 2 | `org_id` | integer | · |  |  |
| 3 | `cost_type` | text | · |  |  |
| 4 | `vendor_slice` | text | ✓ |  |  |
| 5 | `period` | date | · |  |  |
| 6 | `state` | text | · |  |  |
| 7 | `amount_usd` | numeric(14,2) | ✓ |  |  |
| 8 | `blocked_reason` | text | ✓ |  |  |
| 9 | `method` | text | ✓ |  |  |
| 10 | `proxy_metric` | text | ✓ |  |  |
| 11 | `proxy_share` | numeric(9,6) | ✓ |  |  |
| 12 | `pool_degraded` | boolean | · |  | false |
| 13 | `run_id` | bigint | ✓ | FK → `job_run.id` |  |
| 14 | `computed_at` | timestamptz | · |  | now() |

Constraints:

- **`cost_fact_cost_type_check`** (T1, widened) — `cost_type IN ('llm', 'infra_storage',
  'infra_shared', 'data_pipeline', 'vendor_saas', 'vendor_usage')`. `vendor_usage` (Parallel.ai +
  E2B, ADR-0037) added by migration `0015`; no `NOT VALID` needed (a widening CHECK can never
  reject data a narrower one already accepted).
- **`cost_fact_period_grain_by_cost_type`** (BF2, replaces the pre-BF2
  `cost_fact_period_is_month_start`) — `cost_type <> 'vendor_saas' OR period =
  date_trunc('month', period)`. Grain is now cost_type-conditional: `vendor_saas` remains
  permanently month-grain (R8, sponsor carve-out, ADR-0031 §1); the daily categories (`llm`,
  `infra_storage`, `infra_shared`, `data_pipeline`, and — since migration `0015`, T1 — `vendor_usage`)
  admit ANY calendar day, which also includes month-start — pre-cutover month-start history for
  those remains valid, unmodified (R7). This CHECK itself was NOT touched by migration `0015`
  (it already generalizes to any non-`vendor_saas` cost_type, so `vendor_usage` is admitted with no
  DDL change here).
- **`cost_fact_vendor_slice_check`** (BF2, widened; widened again by T1/migration `0015`) —
  `vendor_slice IN ('fathom', 'notion', 'hubspot', 'openai', 'anthropic', 'customer_io',
  'parallel_ai', 'e2b')`. NULL passes vacuously (SQL's NULL/IN semantics).
- **`cost_fact_vendor_slice_matches_cost_type`** (BF2, generalized from a two-way XOR to a
  three-way `CASE`; extended to a four-way `CASE` by T1/migration `0015`) — `vendor_saas ⇔
  vendor_slice IN ('fathom','notion','hubspot','customer_io')`; `llm ⇔ vendor_slice IN
  ('openai','anthropic')` (llm is now ALWAYS per-vendor-sliced, never a NULL-slice aggregate row,
  ADR-0033 §1); `vendor_usage ⇔ vendor_slice IN ('parallel_ai','e2b')` (vendor_usage is likewise
  ALWAYS per-slice, ADR-0037 §4); every other cost_type ⇔ `vendor_slice IS NULL`. Re-added
  `NOT VALID` by migration `0015` for the same reason migration `0012`'s own comment gives:
  pre-cutover `llm` rows already carry `vendor_slice=NULL` under a schema this supersedes; a
  validated `ADD CONSTRAINT` would reject them outright and violate R7 (spec 003)/T1 AC2 (spec 004).
  `NOT VALID` skips that one-time bulk scan (legacy rows are left exactly as they are) while the
  CHECK is still fully enforced on every INSERT/UPDATE from migration `0012`/`0015` onward.
- `cost_fact_blocked_amount_null` — `(state='blocked') = (amount_usd IS NULL)`.
- `cost_fact_blocked_reason_null` — `(state='blocked') = (blocked_reason IS NOT NULL)`.
- `cost_fact_state_check` — `state IN ('computed', 'blocked')`.
- **Two partial unique indexes, UNCHANGED by BF2** (they already key on `period`, so a day row and
  a legacy month-start row for the same (org, cost_type[, vendor_slice]) are already distinct keys
  — no index redesign needed, BF2 AC1(a)/AC3): `cost_fact_uniq_vendor` on `(org_id, cost_type,
  vendor_slice, period) WHERE vendor_slice IS NOT NULL`; `cost_fact_uniq_non_vendor` on `(org_id,
  cost_type, period) WHERE vendor_slice IS NULL`.
- Query-path indexes: `idx_cost_fact_period` on `(period)`; `idx_cost_fact_org` on `(org_id)`;
  `idx_cost_fact_state_reason` on `(state, blocked_reason)`.

---

### `job_run`

Added by `app/db/migrations/0002_job_run.sql` (T5); gained `grain` via
`app/db/migrations/0012_daily_grain_and_llm_vendor_model.sql` (BF2, ADR-0031 §2). One row per
worker run (scheduled or on-demand).

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('job_run_id_seq'::regclass) |
| 2 | `trigger` | text | · |  |  |
| 3 | `triggered_by` | text | ✓ |  |  |
| 4 | `period` | date | · |  |  |
| 5 | `status` | text | · |  | 'running'::text |
| 6 | `started_at` | timestamptz | · |  | now() |
| 7 | `finished_at` | timestamptz | ✓ |  |  |
| 8 | `stats` | jsonb | ✓ |  |  |
| 9 | `grain` | text | · |  | 'month'::text |

Constraints:

- `job_run_trigger_check` — `trigger IN ('scheduled', 'manual')`.
- `job_run_status_check` — `status IN ('running', 'succeeded', 'failed')`.
- **`grain`** (BF2, NEW column) — `NOT NULL DEFAULT 'month' CHECK (grain IN ('day', 'month'))`.
  Every pre-existing row was backfilled to `'month'` (every job_run to date was a `vendor_saas`-era
  monthly run). Lets the reaper and job-status read (ADR-0031 §4/§5) tell the two cadences apart
  without inspecting the period shape.
- **`job_run_period_grain_conditional`** (BF2, replaces the pre-BF2
  `job_run_period_is_month_start`) — `grain <> 'month' OR period = date_trunc('month', period)`. A
  `grain='month'` run's period must still be month-start (unchanged for `vendor_saas` runs); a
  `grain='day'` run's period may be any calendar day.
- Indexes: `idx_job_run_period` on `(period)`; `idx_job_run_status` on `(status)`.

---

### `unattributed_llm`

Added by `app/db/migrations/0004_unattributed_llm.sql` (T9), reconciled to carry `state`/
`blocked_reason` by `app/db/migrations/0009_reconcile_unattributed_llm_state.sql` (F7); gained
`vendor` and its day-grain unique key via
`app/db/migrations/0012_daily_grain_and_llm_vendor_model.sql` (BF2, ADR-0033 §3). LLM cost that
resolves to no org, per (period, vendor). Written by `app/compute/llm_cost.py::
upsert_unattributed_llm` (sole writer for this table, mirroring `cost_fact`'s ADR-0011 discipline).
**BC4 update:** `upsert_unattributed_llm`'s `UnattributedLLM` dataclass now carries a REQUIRED
`vendor` field (one row per (day, vendor), always populated) and the writer now targets the
`unattributed_llm_uniq_period_vendor` (`vendor IS NOT NULL`) arbiter below, not the legacy
`vendor IS NULL` one — see that ticket's own module docstring. The legacy `vendor IS NULL` arbiter
remains valid schema (still holds every pre-BC4 historical row) but has no current real writer.

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('unattributed_llm_id_seq'::regclass) |
| 2 | `period` | date | · |  |  |
| 3 | `amount_usd` | numeric(14,2) | ✓ |  |  |
| 4 | `pct_of_llm` | numeric(9,6) | ✓ |  |  |
| 5 | `run_id` | bigint | · | FK → `job_run.id` |  |
| 6 | `computed_at` | timestamptz | · |  | now() |
| 7 | `state` | text | · |  | 'computed'::text |
| 8 | `blocked_reason` | text | ✓ |  |  |
| 9 | `vendor` | text | ✓ |  |  |

Constraints:

- `unattributed_llm_state_check` — `state IN ('computed', 'blocked')`.
- `unattributed_llm_blocked_amount_null` — `(state='blocked') = (amount_usd IS NULL)`.
- `unattributed_llm_blocked_reason_null` — `(state='blocked') = (blocked_reason IS NOT NULL)`.
- **`vendor`** (BF2, NEW column) — nullable `CHECK (vendor IN ('openai', 'anthropic'))`. NULL
  passes vacuously (every pre-cutover historical row). **BC4 update:** the current writer
  (`app/compute/llm_cost.py::upsert_unattributed_llm`) now always populates a real vendor — every
  NEW row going forward carries `vendor IN ('openai', 'anthropic')`; only historical pre-BC4 rows
  are `vendor IS NULL`.
- The pre-BF2 `unattributed_llm_period_is_month_start` CHECK is DROPPED (this table only ever holds
  `llm`, one of the four daily categories — no vendor_saas-equivalent month-only case to
  preserve). No replacement grain CHECK; `period` admits any day.
- **Two partial unique indexes** (BF2, replaces the pre-BF2 single `unattributed_llm_uniq_period`
  on `(period)` alone) — **deliberately NOT a single plain `(period, vendor)` composite index**,
  contra plan.md's literal DDL snippet (a cited, verified deviation — see migration `0012`'s own
  comment): Postgres never treats two NULLs as equal for uniqueness, so a plain composite index
  would let `ON CONFLICT (period, vendor) DO UPDATE` silently INSERT A DUPLICATE row on every
  re-run for any `vendor IS NULL` row (every legacy row, and every row the current writer
  produces), breaking R3's idempotency guarantee. Split into two partial unique indexes instead,
  mirroring `cost_fact_uniq_vendor`/`cost_fact_uniq_non_vendor`'s own precedent for the identical
  reason: `unattributed_llm_uniq_period_vendor` on `(period, vendor) WHERE vendor IS NOT NULL`
  (BC4's real per-vendor write path — `upsert_unattributed_llm` now targets this arbiter via
  `ON CONFLICT (period, vendor) WHERE vendor IS NOT NULL`); `unattributed_llm_uniq_period_no_vendor`
  on `(period) WHERE vendor IS NULL` (legacy pre-BC4 shape — no current writer targets this arbiter
  any more, but it remains valid schema for the historical NULL-vendor rows it still governs).
- Index `idx_unattributed_llm_state_reason` on `(state, blocked_reason)`.

---

### `azure_cost_line`

Added by `app/db/migrations/0011_azure_cost_line.sql` (AF2, traces R6/R13 — spec 002; plan.md
Data Model Changes); its month-start CHECK dropped by
`app/db/migrations/0012_daily_grain_and_llm_vendor_model.sql` (BF2, ADR-0033 §4 — it feeds the
three Azure-sourced daily categories, so `period` is now a day, not a month-start date). One row
per Azure resource, per bucket-eligible period — the per-resource detail underlying the
Azure-sourced `infra_storage`/`infra_shared`/`data_pipeline` bucket numerators, so the gaps view can
name the specific resource(s) responsible for a degraded/blocked bucket (R6) instead of only saying
"degraded". Written by `app/persistence/azure_cost_line.py` (`replace_period_lines`: delete-then-
insert per period, inside the caller's transaction — never a second `cost_fact` writer, ADR-0011
untouched).

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('azure_cost_line_id_seq'::regclass) |
| 2 | `run_id` | bigint | ✓ | FK → `job_run.id` |  |
| 3 | `period` | date | · |  |  |
| 4 | `bucket` | text | ✓ |  |  |
| 5 | `resource_name` | text | · |  |  |
| 6 | `resource_group` | text | · |  |  |
| 7 | `resource_type` | text | · |  |  |
| 8 | `category` | text | · |  |  |
| 9 | `method` | text | · |  |  |
| 10 | `amount_usd` | numeric(14,4) | ✓ |  |  |
| 11 | `note` | text | · |  | ''::text |
| 12 | `computed_at` | timestamptz | · |  | now() |

Constraints (not visible in the column table above, called out explicitly since this table's
correctness is CHECK-driven):

- **`azure_cost_line_period_is_month_start` — DROPPED by BF2** (migration `0012`); `period` is now
  an unconstrained day (this table feeds the three Azure daily categories only, ADR-0033 §4).
- `azure_cost_line_bucket_check` — `bucket IS NULL OR bucket IN ('infra_storage', 'infra_shared',
  'data_pipeline')`. **Deliberately nullable**, unlike a naive 3-value domain: `bucket = NULL`
  marks an R3-excluded Azure OpenAI / AI-Foundry-Agents line, persisted for audit only and
  excluded from every bucket's sum (decision gate DG-AZ-R3, sponsor-ratified 2026-07-20).
- `azure_cost_line_method_check` — `method IN ('computed', 'approximate', 'assumed',
  'unavailable')`, mirroring `poc_azure_cost_usage.build_live_report`'s per-line honesty states.
- `azure_cost_line_unavailable_amount_null` — `(method = 'unavailable') = (amount_usd IS NULL)`,
  the same null-iff-degraded discipline as `cost_fact_blocked_amount_null`.
- Index `idx_azure_cost_line_period_bucket` on `(period, bucket)` for the gaps view's per-period,
  per-bucket resource-detail read (R6).

---

### `llm_model_cost_line`

**NEW (BF2), added by `app/db/migrations/0012_daily_grain_and_llm_vendor_model.sql`** (traces R15,
R16, R17 — spec 003; plan.md Data Model Changes; ADR-0033 §2). Per-(period, vendor, model)
breakdown detail underlying each vendor's `llm` `cost_fact` slice total, mirroring the
`azure_cost_line` precedent (ADR-0030). Model is unbounded, best-effort free text on the OpenAI side
(R16 — embedded in line-item description text, no clean enum), so it lives here rather than
overloading `cost_fact.vendor_slice`'s CHECK-constrained domain (ADR-0033 §2's explicit rejection).
Written delete-by-(period,vendor)-then-insert through `app/persistence/llm_model_cost_line.py::
replace_period_vendor_lines` (BC5, landed) — **never** a second `cost_fact` writer (ADR-0011).
Populated from `app/compute/llm_cost.py`'s `LLMComputeResult.model_lines_by_vendor` sink via that
module's `persist_llm_model_lines` helper (BC4) — taken directly from each vendor's own Admin Cost
API response (`aggregate_by_model`/verbatim line-item text), with no per-org proxy math applied
(the breakdown is vendor-wide, not per-org — OQ-A4).

| # | Column | Type | Null | Key | Default |
|--:|---|---|:--:|:--:|---|
| 1 | `id` | bigint | · | PK | nextval('llm_model_cost_line_id_seq'::regclass) |
| 2 | `run_id` | bigint | ✓ | FK → `job_run.id` |  |
| 3 | `period` | date | · |  |  |
| 4 | `vendor` | text | · |  |  |
| 5 | `model` | text | · |  |  |
| 6 | `amount_usd` | numeric(14,4) | · |  |  |
| 7 | `method` | text | · |  |  |
| 8 | `note` | text | · |  | ''::text |
| 9 | `computed_at` | timestamptz | · |  | now() |

Constraints:

- `llm_model_cost_line_vendor_check` — `vendor IN ('openai', 'anthropic')`.
- `llm_model_cost_line_method_check` — `method IN ('admin_api_model', 'admin_api_lineitem_besteffort')`
  — distinguishes Anthropic's high-confidence per-model split (R15) from OpenAI's best-effort
  line-item split (R16) so the UI can label the confidence difference honestly, never presenting
  them as equal.
- `run_id` is a nullable FK (like `azure_cost_line.run_id`, unlike `unattributed_llm.run_id`'s
  `NOT NULL`): a raw/manual write is not required to originate from a `job_run`.
- Index `idx_llm_model_cost_line_period_vendor` on `(period, vendor)` for the per-vendor,
  per-period breakdown read (R15/R17), mirroring `idx_azure_cost_line_period_bucket`'s precedent.

Reconciliation (R17, verified by whoever builds BC5/BC6, not asserted here): `SUM(llm_model_cost_line
for vendor, day)` = that vendor's `cost_fact` slice total for the day = the vendor's real Admin API
total; sum across vendors = the day's `llm` total.

---

---
