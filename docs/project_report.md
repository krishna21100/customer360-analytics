# Customer 360 + Churn Analytics Data Platform

**Team:** Krishna Maheshwari (23/IT/084), Parth Aggarwal (23/IT/116)
**Subject:** IT-302 Data Engineering and Analytics
**Evaluation:** April 21–22, 2026

---

## Problem Statement

SaaS companies lose 5–7% of their customer base every year, but rarely have a unified view that connects product usage, billing health, and CRM context. Customer data sits in Postgres (transactions), third-party CRM APIs, event logs, and billing systems — with no single source of truth for analytics or churn prediction. This project builds an end-to-end data platform that ingests from four sources, lands them in a data lake, transforms them through a layered warehouse, trains a churn model, and surfaces insights through an analyst-facing dashboard — runnable locally on DuckDB or in the cloud on AWS free tier.

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         DATA SOURCES (simulated)                        │
│  Postgres CDC      CRM REST API       Billing CSV       App Events      │
│  (customers)       (crm_contacts)     (transactions)    (clickstream)   │
└────────┬──────────────┬─────────────────┬──────────────────┬────────────┘
         │              │                 │                  │
         ▼              ▼                 ▼                  ▼
┌─────────────────────────────────────────────────────────────────────────┐
│        S3 DATA LAKE  (raw/postgres_cdc | raw/crm | raw/billing | ...)   │
│        6 Parquet files · ~23 MB · partitioned by date                   │
└────────────────────────────┬────────────────────────────────────────────┘
                             │
            ┌────────────────┴────────────────┐
            ▼                                 ▼
┌──────────────────────┐           ┌────────────────────────┐
│  DuckDB (local dev)  │           │  Athena + Glue (prod)  │
│  warehouse file      │           │  queries S3 directly   │
└──────────┬───────────┘           └──────────┬─────────────┘
           │                                  │
           └─────────────┬────────────────────┘
                         ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  dbt TRANSFORMATIONS (14 models, 4 layers)                              │
│  staging (4) → intermediate (3) → core / dims+facts (3) → marts (4)     │
└────────────────────────────┬────────────────────────────────────────────┘
                             ▼
                ┌────────────┴────────────┐
                ▼                         ▼
   ┌──────────────────────┐   ┌────────────────────────┐
   │  XGBoost + SHAP      │   │  Streamlit Dashboard   │
   │  churn model         │   │  7 pages · Plotly      │
   └──────────────────────┘   └────────────────────────┘

                   Airflow DAG orchestrates the whole flow
```

## Tech Stack

| Layer              | Tool / Service                                          |
| ------------------ | ------------------------------------------------------- |
| Data generation    | Python, Faker                                           |
| Object storage     | Amazon S3 (free tier)                                   |
| Catalog            | AWS Glue Data Catalog (free tier)                       |
| Warehouse (local)  | DuckDB 0.10                                             |
| Warehouse (cloud)  | Amazon Athena (Presto-backed, free 5 GB/month scan)     |
| Transformations    | dbt-core 1.7 + dbt-duckdb + dbt-athena-community        |
| Orchestration      | Apache Airflow 2.8 (LocalExecutor)                      |
| ML                 | XGBoost 2.0, SHAP, scikit-learn                         |
| Dashboard          | Streamlit + Plotly                                      |
| Cloud clients      | boto3, PyAthena                                         |

## Data Model

- **Staging (4):** `stg_customers`, `stg_crm_contacts`, `stg_billing_transactions`, `stg_app_events` — rename, cast, audit columns.
- **Intermediate (3):** recency/frequency/monetary aggregates per customer.
- **Core (3):** `dim_customer` (**SCD Type 2**, valid_from/valid_to), `fct_transactions`, `fct_events` — both fact tables tied to `customer_sk`.
- **Marts (4):** `mart_customer_360`, `mart_customer_churn_features`, `mart_ltv_cohort`, `mart_churn_scores` — analyst-ready, one-row-per-customer.

---

\newpage

# Page 2 — Results, Deployment, & Delivery

## ML Results (XGBoost churn classifier)

- **ROC-AUC:** 0.84 on hold-out test set (20%, stratified) · 5-fold CV: 0.83 ± 0.01
- **Feature matrix:** 21 features (13 numeric + 8 OHE plan/region dummies)
- **Top 5 SHAP features** (mean |SHAP|):
  1. `login_count_last_30d` — trailing-30-day login frequency
  2. `feature_use_last_30d` — trailing-30-day product engagement
  3. `login_count` — all-time login frequency
  4. `failed_payment_rate` — share of failed billing attempts
  5. `avg_transaction_amount` — mean transaction size (monetary)
- **Risk bucketing (percentile-based):** High (top 15%) · Medium (next 25%) · Low (bottom 60%)
- **Artefacts:** `churn_model.pkl`, `feature_names.json`, `risk_thresholds.json`, plus ROC / PR / confusion-matrix / SHAP importance PNGs.

## Data Quality

- **66 dbt tests** across all layers: `not_null`, `unique`, `accepted_values`, referential integrity, plus custom relationship and volume tests.
- **Audit columns** on every table: `loaded_at`, `source_system`, `updated_at`.
- **Data contracts** documented in `docs/data_contracts.md` — column-level types and business rules enforced at the staging layer.

## Cloud Deployment (AWS free tier)

- **S3 data lake** — 6 Parquet files (customers, CDC changes, crm_contacts, api_pull, billing_transactions, app_events), ~23 MB total.
- **Amazon Athena** querying S3 Parquet directly — **no load step** needed; schema enforced via Glue.
- **Glue Data Catalog** — 4 external tables (`customers`, `crm_contacts`, `billing_transactions`, `app_events`) registered via `deploy/setup_athena.py` (boto3 + Athena DDL).
- **dbt-athena-community** adapter runs the same 14 SQL models against Athena; `prod` target writes Parquet results back to S3.
- Total cost for a full cloud run: **$0.00** (within free-tier Athena scan budget).

## Dashboard — 7 pages

| Page                    | Highlight                                                        |
| ----------------------- | ---------------------------------------------------------------- |
| Overview                | Total / active / churned KPIs, plan & region breakdowns         |
| Churn Risk              | Risk bucket distribution, top 15 high-risk customers            |
| Feature Importance      | SHAP bar chart, feature descriptions                            |
| LTV Cohort              | Avg LTV by signup-month cohort, churn rate by cohort            |
| Billing Health          | Revenue by plan, monthly trend, failed-rate heatmap             |
| 📈 Trend Analysis        | OLS trendlines with R² on 4 key metrics                         |
| 🔍 AI Query Assistant    | **17 natural-language patterns** → SQL → chart/table            |

## How to Run

```bash
# Local (DuckDB end-to-end)
make all              # setup → generate → load → dbt → ML
make dashboard        # launches Streamlit on http://localhost:8501

# Cloud (S3 + Athena + Glue)
export S3_BUCKET=customer360-krishna-datalake
export AWS_DEFAULT_REGION=ap-south-1
make aws-setup        # installs boto3, pyathena, dbt-athena-community
make cloud-run        # generate → upload to S3 → Glue setup → dbt (prod) → ML → dashboard
```

## Key Deliverables Checklist

- [x] 4 simulated data sources with realistic PII and temporal distributions
- [x] S3 data lake with date-partitioned Parquet layout
- [x] 14 dbt models across 4 layers (staging / intermediate / core / marts)
- [x] SCD Type 2 dimension + star-schema facts
- [x] 66 automated dbt data-quality tests
- [x] Airflow DAG orchestrating the full pipeline
- [x] XGBoost churn model (ROC-AUC 0.84) with SHAP explainability
- [x] 7-page Streamlit dashboard with NL query assistant
- [x] Dual-warehouse support: DuckDB (local) + Athena (cloud)
- [x] `deploy/setup_athena.py` provisions Glue DB + external tables via boto3
- [x] AWS-free-tier-only cloud deployment path
- [x] End-to-end reproducibility via `make all` / `make cloud-run`

## Future Improvements

- Migrate `prod` target to **Redshift Serverless** for sub-second analytics queries on large scans.
- Replace the Postgres CDC simulator with **real CDC via Debezium + Kafka** + MSK.
- Add a **real-time streaming layer** (Kinesis Firehose → S3 + Athena) for the app-events source.
- **Temporal ML validation** — time-based train/test splits and model monitoring (drift, PSI).
- **CI/CD via GitHub Actions**: run dbt tests + ML smoke tests on every PR; auto-deploy to AWS on merge to `main`.
