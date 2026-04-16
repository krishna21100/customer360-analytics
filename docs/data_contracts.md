# Data Contracts — Customer 360 + Churn Analytics Platform

A data contract defines the agreement between a data producer (source system) and the
data consumers (this pipeline). It specifies what columns to expect, their types and
allowed values, how fresh data must be, and what happens when the contract is violated.

**Enforcement mechanism:** All contracts below are enforced by dbt tests in
`dbt_project/models/staging/sources.yml` and `schema.yml` files. A failing dbt test
is a contract breach. The pipeline will halt and alert before broken data reaches downstream.

---

## Table of Contents

1. [Source: PostgreSQL CDC (Debezium)](#1-source-postgresql-cdc-debezium)
2. [Source: HubSpot CRM API](#2-source-hubspot-crm-api)
3. [Source: Billing System Export](#3-source-billing-system-export)
4. [Source: App Event Logs](#4-source-app-event-logs)
5. [Breaking Change Protocol](#5-breaking-change-protocol)
6. [Freshness SLAs](#6-freshness-slas)
7. [Test Coverage Matrix](#7-test-coverage-matrix)

---

## 1. Source: PostgreSQL CDC (Debezium)

**Raw table:** `raw.customers`
**dbt staging model:** `stg_customers`
**Owner:** Backend Engineering Team
**Update frequency:** Near-real-time CDC stream; Parquet snapshots written nightly at 01:00 UTC
**Freshness SLA:** Data in `raw.customers` must not be older than 26 hours by pipeline run time

### Expected Schema

| Column | Type | Nullable | Allowed Values | Notes |
|---|---|---|---|---|
| `customer_id` | VARCHAR (UUID) | NOT NULL | Any valid UUID v4 | Primary key. Must be unique across all rows. |
| `email` | VARCHAR | NOT NULL | Valid email format | Used as cross-system join key to HubSpot. Must be unique per customer. |
| `phone` | VARCHAR | NULL OK | Any | Free-text, no format enforcement. |
| `first_name` | VARCHAR | NOT NULL | Any non-empty string | |
| `last_name` | VARCHAR | NOT NULL | Any non-empty string | |
| `created_at` | TIMESTAMP | NOT NULL | Any valid timestamp | Must not be in the future. |
| `updated_at` | TIMESTAMP | NOT NULL | Any valid timestamp | Must be >= created_at. |
| `plan_type` | VARCHAR | NOT NULL | `free`, `basic`, `premium` | **Breaking change if new value added without prior notice.** |
| `region` | VARCHAR | NULL OK | `NA`, `EU`, `APAC`, `LATAM`, `MEA` | Bucketed from country at signup. |
| `city` | VARCHAR | NULL OK | Any | |
| `is_active` | BOOLEAN | NOT NULL | `true`, `false` | |
| `churned_at` | TIMESTAMP | NULL OK | Any valid timestamp | Must be NULL if is_active = true. |
| `loaded_at` | TIMESTAMP | NOT NULL | Pipeline run time | Audit column, set by ingestion script. |
| `source_system` | VARCHAR | NOT NULL | `postgres_cdc` | Audit column. |

### dbt Tests Enforcing This Contract

```yaml
# sources.yml
- name: customers
  columns:
    - name: customer_id  → not_null, unique
    - name: email        → not_null
    - name: plan_type    → accepted_values: [free, basic, premium]
```

### Contract Notes

- The `plan_type` enum is the most likely breaking change vector. If Backend Engineering adds a new plan (e.g. `enterprise`), the `accepted_values` test will fail and block the pipeline. **Coordinate with the data team before deploying new plan types.**
- Soft deletes: churned customers are NOT removed from this table — `is_active` is set to false and `churned_at` is populated. Hard deletes would break SCD Type 2 history.
- CDC events (inserts, updates) are captured by Debezium and written to `data_lake/raw/postgres_cdc/`. The loader script merges these into `raw.customers` on each run.

---

## 2. Source: HubSpot CRM API

**Raw table:** `raw.crm_contacts`
**dbt staging model:** `stg_crm_contacts`
**Owner:** Marketing / Sales Operations Team
**Update frequency:** Nightly API pull at 02:00 UTC via `ingestion/api_simulator.py` (production: Airbyte connector)
**Freshness SLA:** Data must not be older than 26 hours by pipeline run time

### Expected Schema

| Column | Type | Nullable | Allowed Values | Notes |
|---|---|---|---|---|
| `contact_id` | VARCHAR (UUID) | NOT NULL | Any valid UUID v4 | Generated during ingestion. Unique per contact record. |
| `customer_email` | VARCHAR | NOT NULL | Valid email format | Foreign key to `raw.customers.email`. Case-sensitive match. |
| `hubspot_id` | VARCHAR | NULL OK | 6-digit numeric string | Native HubSpot contact ID. Stored as VARCHAR to preserve leading zeros. |
| `lead_source` | VARCHAR | NOT NULL | `organic`, `paid`, `referral`, `direct` | **Breaking change if new value added.** |
| `account_manager` | VARCHAR | NULL OK | Any | Full name of assigned rep. |
| `lifecycle_stage` | VARCHAR | NOT NULL | `lead`, `customer`, `churned` | **Breaking change if new value added.** |
| `created_at` | TIMESTAMP | NOT NULL | Any valid timestamp | HubSpot contact creation time. |
| `loaded_at` | TIMESTAMP | NOT NULL | Pipeline run time | Audit column. |
| `source_system` | VARCHAR | NOT NULL | `hubspot_crm` | Audit column. |

### dbt Tests Enforcing This Contract

```yaml
- name: crm_contacts
  columns:
    - name: contact_id      → not_null, unique
    - name: customer_email  → not_null
    - name: lead_source     → accepted_values: [organic, paid, referral, direct]
    - name: lifecycle_stage → accepted_values: [lead, customer, churned]
```

### Contract Notes

- Not every customer has a CRM contact record. The join in `int_customer_enriched` is a LEFT JOIN — missing CRM data is acceptable and expected for customers acquired before HubSpot was integrated.
- `lifecycle_stage` in HubSpot is updated manually by the sales team and may lag `is_active` in the PostgreSQL source by 12–24 hours. Do not use it as the canonical churn signal — use `raw.customers.is_active` instead.
- If HubSpot adds a new lifecycle stage (e.g. `prospect`), the `accepted_values` test will fail. Contact the data team before deploying HubSpot workflow changes that affect lifecycle_stage values.

---

## 3. Source: Billing System Export

**Raw table:** `raw.billing_transactions`
**dbt staging model:** `stg_billing_transactions`
**Owner:** Finance / Payments Team
**Update frequency:** Nightly file export at 01:30 UTC, loaded as Parquet to `data_lake/raw/billing/`
**Freshness SLA:** Data must not be older than 26 hours by pipeline run time

### Expected Schema

| Column | Type | Nullable | Allowed Values | Notes |
|---|---|---|---|---|
| `transaction_id` | VARCHAR (UUID) | NOT NULL | Any valid UUID v4 | Primary key. Must be unique — no duplicate transaction IDs. |
| `customer_id` | VARCHAR (UUID) | NOT NULL | Valid UUID matching `raw.customers.customer_id` | Every transaction must belong to a known customer. |
| `amount` | DOUBLE | NOT NULL | > 0 | Must be positive. Negative amounts indicate a data bug. Enforced by custom dbt test `amount_not_negative`. |
| `currency` | VARCHAR | NOT NULL | `USD` | Currently USD-only. Multi-currency support planned for Q3. |
| `status` | VARCHAR | NOT NULL | `success`, `failed`, `refunded` | **Breaking change if new value added.** |
| `plan_type` | VARCHAR | NOT NULL | `free`, `basic`, `premium` | Plan at time of billing — may differ from current plan. |
| `billing_period_start` | TIMESTAMP | NOT NULL | 1st of a calendar month | Must be <= billing_period_end. |
| `billing_period_end` | TIMESTAMP | NOT NULL | Last day of a calendar month | Must be >= billing_period_start. |
| `created_at` | TIMESTAMP | NOT NULL | Any valid timestamp | Billing attempt initiation time. |
| `loaded_at` | TIMESTAMP | NOT NULL | Pipeline run time | Audit column. |
| `source_system` | VARCHAR | NOT NULL | `billing_system` | Audit column. |

### dbt Tests Enforcing This Contract

```yaml
- name: billing_transactions
  columns:
    - name: transaction_id → not_null, unique
    - name: customer_id    → not_null
    - name: amount         → not_null, amount_not_negative (custom test)
    - name: status         → accepted_values: [success, failed, refunded]
```

### Contract Notes

- The `amount_not_negative` custom test is defined in `dbt_project/macros/test_amount_not_negative.sql`. It rejects any transaction where `amount < 0`.
- Refunds should be represented as a `status = 'refunded'` row with a positive amount, not as a negative-amount row. Negative amounts from the billing system indicate a data quality issue and will fail the pipeline.
- `plan_type` on transactions is denormalised at billing time. It will not match a customer's current plan if they have upgraded or downgraded since the transaction was created. This is by design — it preserves historical billing accuracy.
- The billing system does not guarantee idempotent exports. The loader uses `DROP TABLE IF EXISTS` to ensure clean reloads on each run.

---

## 4. Source: App Event Logs

**Raw table:** `raw.app_events`
**dbt staging model:** `stg_app_events`
**Owner:** Product Engineering Team
**Update frequency:** Continuous event stream; Parquet files batched and written to `data_lake/raw/events/` hourly; pipeline runs daily at 03:00 UTC
**Freshness SLA:** Data must not be older than 26 hours by pipeline run time (daily batch cadence)

### Expected Schema

| Column | Type | Nullable | Allowed Values | Notes |
|---|---|---|---|---|
| `event_id` | VARCHAR (UUID) | NOT NULL | Any valid UUID v4 | Primary key. Must be globally unique across all events. |
| `customer_id` | VARCHAR (UUID) | NOT NULL | Valid UUID matching `raw.customers.customer_id` | All events must be attributable to a known customer. |
| `event_type` | VARCHAR | NOT NULL | `login`, `page_view`, `feature_use`, `export`, `api_call` | **Breaking change if new event type added or existing type renamed.** |
| `event_timestamp` | TIMESTAMP | NOT NULL | Any valid timestamp | UTC. Must not be in the future. |
| `session_id` | VARCHAR (UUID) | NOT NULL | Any valid UUID v4 | Groups events within 30-minute idle-timeout sessions. |
| `properties` | VARCHAR (JSON) | NULL OK | Valid JSON object | Schema varies by event_type. See per-type schemas below. |
| `loaded_at` | TIMESTAMP | NOT NULL | Pipeline run time | Audit column. |
| `source_system` | VARCHAR | NOT NULL | `app_tracking` | Audit column. |

### Per-Event-Type `properties` Schema

| event_type | Required keys | Optional keys |
|---|---|---|
| `login` | `ip` | `user_agent`, `page` |
| `page_view` | `page`, `ip` | `user_agent`, `referrer` |
| `feature_use` | `feature_name`, `ip` | `page` |
| `export` | `page`, `ip` | `format` (csv, xlsx, json) |
| `api_call` | `ip` | `endpoint`, `method` |

Allowed `feature_name` values: `dashboard`, `reports`, `export`, `api`, `settings`

### dbt Tests Enforcing This Contract

```yaml
- name: app_events
  columns:
    - name: event_id   → not_null, unique
    - name: customer_id → not_null
    - name: event_type  → accepted_values: [login, page_view, feature_use, export, api_call]
```

### Contract Notes

- This is the highest-volume table in the warehouse (~230K rows per daily batch in development; expected 10–50M rows/day in production). Partition by `event_timestamp` date when migrating to Snowflake/BigQuery.
- New event types require a pipeline code change in two places: (1) `accepted_values` in `sources.yml`, (2) activity summary aggregations in `int_customer_activity_summary.sql`. Coordinate with the data team before launching new event types.
- The `properties` column is stored as raw JSON string (VARCHAR). Callers should use JSON parsing functions (`json_extract_string()` in DuckDB) rather than assuming a fixed schema.
- Duplicate events (same `event_id`) will cause the `unique` test to fail. The tracking system is responsible for deduplication at source.

---

## 5. Breaking Change Protocol

A **breaking change** is any modification to a source schema that causes one or more dbt tests to fail or causes the pipeline to produce incorrect results silently.

### What Counts as a Breaking Change

| Change Type | Impact | Severity |
|---|---|---|
| Column renamed | JOIN or SELECT fails | 🔴 Critical |
| Column removed | SELECT fails | 🔴 Critical |
| New enum value added to `plan_type`, `status`, `event_type`, etc. | `accepted_values` test fails | 🔴 Critical |
| Data type changed (e.g. VARCHAR → INTEGER) | Cast error or silent truncation | 🔴 Critical |
| Column added (new nullable column) | No immediate failure | 🟡 Warning — update schema.yml |
| Data volume drops > 50% | Row count check fails | 🟡 Warning |
| NULL rate increases on NOT NULL columns | `not_null` test fails | 🔴 Critical |

### Protocol for Source Teams

1. **Before deploying a change:** Open a ticket with the Data Engineering team at least **3 business days** before the change goes to production.
2. **For additive changes (new columns):** Update `dbt_project/models/staging/sources.yml` and relevant `schema.yml` files before the source change deploys.
3. **For enum changes (new plan type, new event type):** Update `accepted_values` lists in `sources.yml` and `schema.yml`, and update any SQL that filters or aggregates on those values (e.g. `int_customer_activity_summary.sql`).
4. **For renames or removals:** Coordinate a coordinated deployment where the staging SQL and the source change go live together. A staging freeze (no source changes) is enforced during the 24 hours before a major release.

### What Happens When the Contract Breaks

1. The nightly Airflow DAG runs `dbt test` after `dbt run`.
2. A failing test causes the DAG task `dbt_test` to fail with exit code 1.
3. Airflow marks the DAG run as **FAILED** and sends an alert to the `#data-alerts` Slack channel.
4. Downstream ML scoring (`ml_train_churn_model`, `ml_score_churn`) **do not run** — they are downstream of `dbt_test` in the DAG.
5. The on-call data engineer investigates within 2 hours (SLA for P1 pipeline failures).
6. If the source change was unannounced, a **postmortem** is required from the source team.

### Backwards-Compatible Changes (No Coordination Required)

- Adding a new nullable column with a default value
- Increasing VARCHAR column length
- Adding a new table that is not yet referenced by the pipeline

---

## 6. Freshness SLAs

The pipeline runs daily at **03:00 UTC**. All source data must be available and current before this time.

| Source | Max Allowed Age at Pipeline Run | Check Method |
|---|---|---|
| `raw.customers` (PostgreSQL CDC) | 26 hours | dbt source freshness on `loaded_at` |
| `raw.crm_contacts` (HubSpot API) | 26 hours | dbt source freshness on `loaded_at` |
| `raw.billing_transactions` (Billing export) | 26 hours | dbt source freshness on `loaded_at` |
| `raw.app_events` (Event stream) | 26 hours | dbt source freshness on `loaded_at` |
| `marts.churn_scores` (ML output) | 26 hours | Manual check via `scored_at` column |

To run a freshness check manually:

```bash
cd dbt_project
dbt source freshness --profiles-dir .
```

A freshness failure does not stop `dbt run` but does trigger a Slack alert via the Airflow DAG.

---

## 7. Test Coverage Matrix

This matrix shows which tests enforce each contract column across the pipeline layers.

| Column / Rule | sources.yml | stg schema.yml | int schema.yml | core schema.yml | marts schema.yml |
|---|---|---|---|---|---|
| `customer_id` not_null + unique | ✓ | ✓ | ✓ | ✓ | ✓ |
| `email` not_null | ✓ | ✓ | ✓ | ✓ | — |
| `plan_type` accepted_values | ✓ | ✓ | ✓ | ✓ | — |
| `lead_source` accepted_values | ✓ | ✓ | — | — | — |
| `lifecycle_stage` accepted_values | ✓ | ✓ | — | — | — |
| `transaction_id` not_null + unique | ✓ | — | — | ✓ | — |
| `amount` not_null + not_negative | ✓ | ✓ | — | ✓ | — |
| `status` accepted_values | ✓ | — | — | — | — |
| `event_id` not_null + unique | ✓ | ✓ | — | ✓ | — |
| `event_type` accepted_values | ✓ | ✓ | — | ✓ | — |
| `customer_sk` not_null + unique | — | — | — | ✓ | — |
| `churn_label` not_null | — | — | — | — | ✓ |
| `is_current` not_null | — | — | — | ✓ | — |
| `cohort_size` not_null | — | — | — | — | ✓ |
| `scored_customer_id` unique | — | — | — | — | ✓ |

**Total dbt tests:** 65 (as of last `dbt test` run — see `dbt_project/target/run_results.json` for latest)

---

*Last updated: 2026-04-06 | Maintained by: Data Engineering Team*
*To propose contract changes, open a PR modifying this file and the relevant sources.yml.*
