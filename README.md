# Customer 360 + Churn Analytics Data Platform

**Subject:** IT-302 Data Engineering and Analytics
**Team:** Krishna Maheshwari (23/IT/084) · Parth Aggarwal (23/IT/116)

---

## Problem Statement

Customer churn is one of the largest controllable cost drivers for subscription businesses, yet most teams react to churn *after* it happens rather than predicting it. This platform ingests multi-source customer data (CRM, billing, app events) into a layered data warehouse, applies dimensional modelling best practices, and trains a machine learning model that scores every customer daily so the Customer Success team can intervene before a customer leaves.

---

## Architecture Overview

Two interchangeable execution paths — same dbt SQL, different warehouse adapter:

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         DATA SOURCES (simulated)                        │
│  PostgreSQL CDC   │   HubSpot CRM API   │   Billing CSV   │  App Events │
└────────┬───────────────┬────────────────────┬────────────────┬──────────┘
         │               │                    │                │
         ▼               ▼                    ▼                ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                       PARQUET DATA LAKE                                 │
│  data_lake/raw/postgres_cdc/   data_lake/raw/crm/                       │
│  data_lake/raw/billing/        data_lake/raw/events/                    │
│   (6 Parquet files · ~23 MB)                                            │
└───────────┬────────────────────────────────────┬────────────────────────┘
            │                                    │  deploy/upload_to_s3.py
            │                                    ▼
            │               ┌──────────────────────────────────────┐
            │               │   S3 DATA LAKE (AWS free tier)       │
            │               │   s3://customer360-krishna-datalake/ │
            │               │     raw/postgres_cdc/                │
            │               │     raw/crm/                         │
            │               │     raw/billing/                     │
            │               │     raw/events/                      │
            │               └──────────────┬───────────────────────┘
            │  loaders/                    │
            │  load_to_duckdb.py           │  deploy/setup_athena.py
            │                              │  (Glue DB + external tables)
            ▼                              ▼
┌──────────────────────────┐   ┌────────────────────────────────────┐
│  DUCKDB WAREHOUSE (LOCAL)│   │  AMAZON ATHENA + GLUE DATA CATALOG │
│  warehouse/*.duckdb      │   │  customer360 db · 4 external tables│
│  40 MB, single-file      │   │  queries S3 Parquet directly       │
└───────────┬──────────────┘   └──────────────┬─────────────────────┘
            │                                 │
            └──────────────┬──────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  dbt TRANSFORMATIONS — 14 models in 4 layers                            │
│  staging (views) → intermediate (views) → core (tables) → marts (tables)│
│  Local:  dbt run (target=dev, DuckDB)                                   │
│  Cloud:  dbt run --target prod   (dbt-athena-community adapter)         │
└───────────────┬─────────────────────────────────────────────────────────┘
                │                              │
       ┌────────▼─────────┐         ┌──────────▼───────────┐
       │   ML PIPELINE    │         │   STREAMLIT DASH     │
       │  XGBoost + SHAP  │         │  7 pages · Plotly    │
       │  Batch scoring   │         │  + NL query assistant│
       │  (DuckDB or      │         │  (DuckDB or          │
       │   Athena via     │         │   PyAthena via       │
       │   ATHENA_MODE)   │         │   ATHENA_MODE)       │
       └────────┬─────────┘         └──────────────────────┘
                │
       ┌────────▼────────┐
       │  ORCHESTRATION  │
       │  Apache Airflow │
       │  DAG: daily 2am │
       └─────────────────┘
```

---

## Tech Stack

| Layer               | Technology                                              | Version    |
|---------------------|---------------------------------------------------------|------------|
| Warehouse (local)   | DuckDB                                                  | 0.10+      |
| Warehouse (cloud)   | Amazon Athena (free 5 GB/month scan)                    | —          |
| Object store (cloud)| Amazon S3 (free tier)                                   | —          |
| Catalog (cloud)     | AWS Glue Data Catalog (free tier)                       | —          |
| Transformations     | dbt-core + dbt-duckdb + dbt-athena-community            | 1.7.x      |
| Cloud clients       | boto3, PyAthena                                         | latest     |
| Orchestration       | Apache Airflow                                          | 2.10.2     |
| ML Model            | XGBoost                                                 | 2.x        |
| ML Utilities        | scikit-learn, SHAP, joblib                              | latest     |
| Dashboard           | Streamlit + Plotly                                      | latest     |
| Data Generation     | Faker + Pandas + PyArrow (Parquet)                      | latest     |
| Language            | Python                                                  | 3.12       |
| File Format         | Apache Parquet                                          | —          |

---

## Data Model

### Lineage

```
raw.customers ──────────────────────────────────┐
raw.crm_contacts ────────────────────────────── │ ──► stg_* (views)
raw.billing_transactions ────────────────────── │
raw.app_events ─────────────────────────────────┘
        │
        ▼
int_customer_enriched          (customers + CRM joined on email)
int_customer_billing_summary   (LTV, transaction counts, failed payments)
int_customer_activity_summary  (sessions, events, recency, feature use)
        │
        ▼
dim_customer  (SCD Type 2 — surrogate key customer_sk)
fct_transactions  (billing facts → dim_customer via customer_sk)
fct_events        (event facts   → dim_customer via customer_sk)
        │
        ▼
mart_customer_churn_features  (17-column ML input table)
mart_customer_360             (22-column wide denormalised BI table)
mart_churn_scores             (ML output: churn_probability + risk_bucket)
mart_ltv_cohort               (cohort aggregates by signup month + plan)
```

### Key Tables

| Table | Layer | Type | Rows | Description |
|---|---|---|---|---|
| `dim_customer` | Core | Table | 500 | SCD Type 2 customer dimension; surrogate key `customer_sk` |
| `fct_transactions` | Core | Table | ~4,900 | Transaction facts linked via `customer_sk` |
| `fct_events` | Core | Table | ~228K | App event facts linked via `customer_sk` |
| `mart_customer_churn_features` | Marts | Table | 500 | 17 ML features per customer |
| `mart_customer_360` | Marts | Table | 500 | One wide row per customer for BI |
| `mart_churn_scores` | Marts | Table | 500 | Daily ML scores (churn probability + risk bucket) |
| `mart_ltv_cohort` | Marts | Table | ~90 | Avg LTV grouped by cohort month + plan type |

---

## ML Pipeline

### Features (21 total)

| # | Feature | Type | Signal |
|---|---|---|---|
| 1 | `days_since_last_activity` | Numeric | Recency |
| 2 | `login_count_last_30d` | Numeric | Recency / Frequency |
| 3 | `feature_use_last_30d` | Numeric | Recency / Frequency |
| 4 | `login_count` | Numeric | All-time frequency |
| 5 | `feature_use_count` | Numeric | All-time frequency |
| 6 | `total_sessions` | Numeric | Frequency |
| 7 | `total_events` | Numeric | Frequency |
| 8 | `lifetime_value` | Numeric | Monetary |
| 9 | `avg_transaction_amount` | Numeric | Monetary |
| 10 | `total_transactions` | Numeric | Monetary |
| 11 | `failed_payments` | Numeric | Billing health |
| 12 | `failed_payment_rate` | Numeric | Billing health |
| 13 | `account_age_days` | Numeric | Tenure |
| 14–16 | `plan_type_*` | OHE | Plan tier |
| 17–21 | `region_*` | OHE | Geography |

### Model Results

| Metric | Value |
|---|---|
| Algorithm | XGBoost Classifier |
| Train / Test split | 80 / 20 (stratified) |
| ROC-AUC (test set) | **0.804** |
| ROC-AUC (5-fold CV) | **0.848 ± 0.04** |
| Training rows | 500 customers · 20% churn prevalence |

### Risk Buckets

| Bucket | Threshold | Count | Share |
|---|---|---|---|
| **High** | prob ≥ 0.797 | 75 | 15% |
| **Medium** | 0.301 ≤ prob < 0.797 | 125 | 25% |
| **Low** | prob < 0.301 | 300 | 60% |

Thresholds are computed from the 60th and 85th percentiles of the full-dataset predicted probability distribution so risk-bucket proportions remain stable across retrains.

### Evaluation Plots (`ml/models/`)

| File | Description |
|---|---|
| `roc_curve.png` | ROC curve — AUC = 0.804 |
| `pr_curve.png` | Precision-Recall curve — AP = 0.55 |
| `confusion_matrix.png` | Confusion matrix on 100-row test set |
| `feature_importance.png` | SHAP top-10 feature importance bar chart |

---

## How to Run

### Prerequisites

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
mkdir -p warehouse data_lake/output ml/models
```

### Run the Full Pipeline

**Local (DuckDB):**

```bash
make all
# Runs: generate → load → dbt-run → dbt-test → ml-train → ml-score
```

**Cloud (S3 + Athena + Glue — AWS free tier only):**

```bash
export S3_BUCKET=customer360-krishna-datalake
export AWS_DEFAULT_REGION=ap-south-1
make aws-setup        # installs boto3, pyathena, dbt-athena-community
make cloud-run
# Runs: generate → upload to S3 → Glue catalog setup
#       → dbt run --target prod (Athena) → ML (ATHENA_MODE) → dashboard (ATHENA_MODE)
```

The cloud pipeline exercises exactly the same 14 dbt SQL models as the local pipeline — only the warehouse adapter changes. Athena queries the S3 Parquet files directly via Glue Data Catalog, so there is no warehouse-loading step.

### AWS Cloud Pipeline — What Gets Deployed

| Component                | Service                        | Notes                                                                         |
|--------------------------|--------------------------------|-------------------------------------------------------------------------------|
| Raw data lake            | Amazon S3                      | `s3://customer360-krishna-datalake/raw/<source>/` — 6 Parquet files, ~23 MB  |
| Query-result staging     | Amazon S3                      | `s3://.../athena-results/` and `s3://.../dbt-staging/`                        |
| Schema catalog           | AWS Glue Data Catalog          | Database `customer360` with 4 external tables over the raw zone               |
| Warehouse compute        | Amazon Athena                  | Serverless SQL over S3 Parquet (free 5 GB scan/month)                         |
| Transformations          | dbt-athena-community           | `profiles.yml` target `prod` — writes Parquet mart tables back to S3         |
| ML scoring               | PyAthena + boto3               | `ATHENA_MODE=true python ml/train_churn_model.py && python ml/score_churn.py` |
| Dashboard (cloud)        | Streamlit + PyAthena           | `ATHENA_MODE=true streamlit run dashboard/app.py`                             |

Provisioning script: [`deploy/setup_athena.py`](deploy/setup_athena.py) — creates the Glue database, ensures the Athena results prefix, and runs `CREATE EXTERNAL TABLE IF NOT EXISTS` DDL for all four sources. Re-runnable and idempotent (`--drop-first` recreates tables).

### Individual Steps

```bash
make generate      # Synthetic data: customers, billing, events, CDC, CRM API
make load          # Load Parquet files → DuckDB raw schema
make dbt-run       # dbt: staging → intermediate → core → marts
make dbt-test      # 66 data quality tests
make ml-train      # Train XGBoost; saves model + 4 evaluation plots
make ml-score      # Batch-score all 500 customers; writes to DuckDB + Parquet
```

Cloud-only step targets:

```bash
make s3-upload            # Upload data_lake/raw/*.parquet → s3://<bucket>/raw/
make athena-setup         # Create Glue db + 4 external tables (boto3 + Athena DDL)
make dbt-prod             # dbt run --target prod   (Athena adapter)
make ml-cloud             # ATHENA_MODE=true for both ml/train and ml/score
make dashboard-cloud      # ATHENA_MODE=true streamlit run dashboard/app.py
```

### dbt Docs

```bash
make dbt-docs
# Generates docs and serves at http://localhost:8082
# (port 8082 to avoid conflict with Airflow on 8080)
```

Or manually:
```bash
cd dbt_project
PROJECT_ROOT=$(pwd)/.. ../.venv/bin/dbt docs generate --profiles-dir .
PROJECT_ROOT=$(pwd)/.. ../.venv/bin/dbt docs serve --profiles-dir . --port 8082
```

### Streamlit Dashboard

```bash
source .venv/bin/activate
streamlit run dashboard/app.py
# Opens at http://localhost:8501
```

Pages available (7 total):
- **Overview** — customer counts, avg LTV, churn probability distribution
- **Churn Risk** — risk bucket bar chart, top-15 high-risk customer table
- **Feature Importance** — SHAP top-10 plot
- **LTV Cohort** — line chart of avg LTV by signup-month cohort
- **Billing Health** — revenue by plan, transaction status, monthly trend, heatmap
- **📈 Trend Analysis** — OLS trendlines with R² annotations on 4 key metrics
- **🔍 AI Query Assistant** — natural-language → SQL, 17 query patterns

All pages respond to **Plan Type** and **Region** sidebar filters.

### Airflow Pipeline

```bash
# Step 1 — Create isolated Airflow venv (Python 3.12 compatible)
bash airflow/setup_airflow.sh

# Step 2 — Start services
export AIRFLOW_HOME=/Users/krishnamaheshwari/Projects/project-c/airflow
export AIRFLOW__CORE__LOAD_EXAMPLES=False
source .venv-airflow/bin/activate

airflow webserver -p 8080 &   # Terminal 1
airflow scheduler &            # Terminal 2
# UI → http://localhost:8080  (admin / admin)
```

DAG task groups (runs daily at 02:00 UTC, `retries=2` on every task):

```
ingest (parallel)
  ├── ingest_cdc
  └── ingest_api
        │
   warehouse
        └── load_to_warehouse
                 │
           transform (sequential)
                 ├── dbt_run_staging
                 ├── dbt_run_intermediate
                 ├── dbt_run_core
                 └── dbt_run_marts
                          │
                       quality
                          └── dbt_test
                                   │
                                  ml
                                  ├── ml_train
                                  └── ml_score
```

---

## Project Structure

```
project-c/
├── airflow/
│   ├── setup_airflow.sh             Airflow 2.10.2 isolated venv setup
│   └── dags/
│       └── customer360_pipeline.py  5-group DAG with retries=2
│
├── dashboard/
│   └── app.py                       5-page Streamlit dashboard
│
├── data_generation/
│   └── generate_data.py             Synthetic data (500 customers, 228K events)
│
├── ingestion/
│   ├── cdc_simulator.py             Debezium-style CDC simulation (50 events/run)
│   └── api_simulator.py             HubSpot API pull simulation (100 contacts/run)
│
├── loaders/
│   └── load_to_duckdb.py            Parquet → DuckDB raw schema (idempotent)
│
├── dbt_project/
│   ├── dbt_project.yml
│   ├── profiles.yml                 DuckDB connection (path via PROJECT_ROOT env var)
│   └── models/
│       ├── staging/                 4 views — stg_customers, stg_crm_contacts,
│       │                            stg_billing_transactions, stg_app_events
│       ├── intermediate/            3 views — int_customer_enriched,
│       │                            int_customer_billing_summary,
│       │                            int_customer_activity_summary
│       ├── core/                    3 tables — dim_customer (SCD2),
│       │                            fct_transactions, fct_events
│       └── marts/                   4 tables — mart_customer_churn_features,
│                                    mart_customer_360, mart_churn_scores,
│                                    mart_ltv_cohort
│
├── ml/
│   ├── train_churn_model.py         XGBoost training + 4 evaluation plots
│   ├── score_churn.py               Batch scoring → DuckDB + Parquet
│   └── models/
│       ├── churn_model.pkl          Serialised XGBoost model (152 KB)
│       ├── feature_names.json       21 ordered feature names
│       ├── risk_thresholds.json     Percentile thresholds {low, high}
│       ├── feature_importance.png   SHAP top-10 bar chart
│       ├── roc_curve.png            ROC curve — AUC 0.804
│       ├── pr_curve.png             Precision-Recall — AP 0.55
│       ├── confusion_matrix.png     Confusion matrix (test set)
│       └── model_card.md            Full model card
│
├── warehouse/
│   └── customer360.duckdb           40 MB analytical warehouse
│
├── data_lake/
│   ├── raw/
│   │   ├── postgres_cdc/            Customer CDC snapshots (Parquet)
│   │   ├── crm/                     HubSpot API pull files (Parquet)
│   │   ├── billing/                 Billing transaction exports (Parquet)
│   │   └── events/                  App event stream (Parquet, ~22 MB)
│   └── output/
│       └── churn_scores_YYYYMMDD.parquet  Daily ML scoring output
│
├── docs/
│   └── data_contracts.md            Source/target data contracts + SLAs
│
├── Makefile                         One-command build targets
├── requirements.txt                 Core Python dependencies
├── requirements-airflow.txt         Airflow isolated venv dependencies
└── README.md                        This file
```

---

## Data Quality

### dbt Tests (66)

| Test type | Count | Where |
|---|---|---|
| `not_null` | ~40 | All layers |
| `unique` | ~10 | Primary keys at each layer |
| `accepted_values` | ~12 | `plan_type`, `status`, `event_type`, `lifecycle_stage` |
| Custom (`amount_not_negative`) | 1 | `stg_billing_transactions` |

All tests run nightly via the `quality.dbt_test` Airflow task. Pipeline halts if any test fails — downstream ML tasks do not execute.

### Audit Columns

Every model includes `loaded_at TIMESTAMP` and `source_system VARCHAR` for lineage tracing.

### Data Freshness SLA

All raw tables must be ≤ 26 hours old by 03:00 UTC. Checked via `loaded_at` in dbt source freshness.

### Data Contracts (`docs/data_contracts.md`)

| Source | Breaking change protocol |
|---|---|
| `raw.customers` | 3-business-day notice for new enum values in `plan_type` |
| `raw.billing_transactions` | Refunds as `status='refunded'`; never negative amounts |
| `raw.app_events` | New `event_type` values require advance notice (breaks `accepted_values` test) |

### Column Documentation

180 / 180 columns documented across all dbt models (run `make dbt-docs` to browse).

---

## Screenshots

| Screenshot | Description |
|---|---|
| `screenshots/dashboard_overview.png` | Streamlit Overview page |
| `screenshots/dashboard_churn_risk.png` | Top-15 high-risk customer table |
| `screenshots/dashboard_ltv_cohort.png` | LTV by signup cohort line chart |
| `screenshots/dashboard_billing.png` | Revenue by plan + monthly trend |
| `screenshots/airflow_dag.png` | Airflow task group graph |
| `screenshots/dbt_lineage.png` | dbt docs lineage DAG |

---

## Data Summary

| Entity | Count |
|---|---|
| Customers | 500 |
| Active customers | 400 (80%) |
| Churned customers | 100 (20%) |
| Billing transactions | ~4,900 |
| App events | ~228,000 |
| Avg Lifetime Value | $621.79 |
| High-risk customers | 75 (15%) |
| Medium-risk customers | 125 (25%) |
| Low-risk customers | 300 (60%) |

---

## Future Improvements

1. **Real-time scoring** — Replace daily batch with a Kafka consumer that scores customers within minutes of a churn-signal event (e.g., failed payment, login drop-off).
2. **Temporal features** — Add rolling 7/30/90-day trend slopes for logins and revenue to capture declining-engagement patterns the current model misses.
3. **Hyperparameter tuning** — Run Optuna grid search once training data exceeds 2,000 rows for more stable XGBoost configuration.
4. **MLflow experiment tracking** — Log every training run (params, metrics, artefacts) for reproducibility and model registry management.
5. **Great Expectations** — Replace dbt `accepted_values` tests with a Great Expectations suite for richer data profiling and HTML reports.
6. **Alerting** — Hook Airflow task failures into Slack/PagerDuty; alert Customer Success when a customer transitions from Low → High risk.
7. **dbt incremental models** — Switch `fct_events` and `fct_transactions` from `table` to `incremental` materialisations to avoid full-table rebuilds at scale.
8. **Containerisation** — Wrap the full pipeline in Docker Compose (DuckDB, Airflow, Streamlit) for portable, one-command deployment.
