# AWS Cloud Deployment Guide — Customer 360 Platform

> **Design principle:** The local DuckDB pipeline remains fully functional.
> AWS is a parallel deployment path, not a replacement. Run `make all` locally at
> any time without touching AWS configuration.

---

## Architecture Overview

```
┌──────────────────────────────────────────────────────────────────────────┐
│                         DATA SOURCES (simulated)                         │
│   PostgreSQL CDC (Debezium)  │  HubSpot CRM API  │  App Event Stream    │
└────────────┬─────────────────┴────────┬────────────┴──────┬──────────────┘
             │                          │                    │
             │  deploy/upload_to_s3.py  │                    │
             ▼                          ▼                    ▼
┌──────────────────────────────────────────────────────────────────────────┐
│                        AMAZON S3  (Data Lake)                            │
│  s3://bucket/raw/postgres_cdc/   s3://bucket/raw/crm/                   │
│  s3://bucket/raw/billing/        s3://bucket/raw/events/                │
│                             (Parquet, partitioned by date)               │
└─────────────────┬────────────────────────────┬───────────────────────────┘
                  │                            │
         ┌────────▼────────┐        ┌──────────▼──────────┐
         │  AWS Glue       │        │  AWS Glue           │
         │  Data Catalog   │        │  ETL (optional)     │
         │  (schema reg.)  │        │  (type coercion)    │
         └────────┬────────┘        └──────────┬──────────┘
                  │                            │
         ┌────────▼────────┐        ┌──────────▼──────────┐
         │  Amazon Athena  │        │  Amazon Redshift    │
         │  (serverless    │        │  Serverless         │
         │   SQL on S3)    │        │  (full warehouse)   │
         └────────┬────────┘        └──────────┬──────────┘
                  │                            │
                  └──────────┬─────────────────┘
                             │  dbt run --target athena | redshift_serverless
                             ▼
            ┌────────────────────────────────────┐
            │  dbt Transformations               │
            │  staging → intermediate            │
            │  → core → marts                   │
            │  (same SQL, different target)      │
            └───────────────┬────────────────────┘
                            │
               ┌────────────▼────────────┐
               │   Amazon MWAA           │
               │   (Managed Airflow)     │
               │   DAG: daily 02:00 UTC  │
               └────────────┬────────────┘
                            │
          ┌─────────────────▼──────────────────────┐
          │             ML Pipeline                 │
          │  train_churn_model.py  (EC2 / SageMaker)│
          │  score_churn.py        (Lambda / EC2)   │
          └─────────────────┬──────────────────────┘
                            │
               ┌────────────▼────────────┐
               │   Streamlit Dashboard   │
               │   (ECS Fargate /        │
               │    EC2 / Streamlit      │
               │    Community Cloud)     │
               └─────────────────────────┘
```

### AWS Service ↔ Local Equivalent

| Local component | AWS equivalent | Notes |
|---|---|---|
| `data_lake/raw/*.parquet` | **Amazon S3** | Parquet files organized by source prefix |
| `warehouse/customer360.duckdb` | **Redshift Serverless** or **Amazon Athena** | See Warehouse Options below |
| dbt-duckdb | **dbt-redshift** or **dbt-athena-community** | Same SQL models, different adapter |
| Local Airflow | **Amazon MWAA** (Managed Workflows for Apache Airflow) | Same DAG file, S3-hosted |
| `streamlit run dashboard/app.py` | **ECS Fargate** or **EC2** or **Streamlit Community Cloud** | — |
| Local ML training | **Amazon SageMaker** or EC2 | `train_churn_model.py` runs unchanged |

---

## Prerequisites

### AWS CLI + credentials

```bash
# Install AWS CLI v2
brew install awscli           # macOS
# or: https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html

# Configure default profile
aws configure
# AWS Access Key ID:     <your key>
# AWS Secret Access Key: <your secret>
# Default region:        us-east-1
# Output format:         json

# Verify
aws sts get-caller-identity
```

### Python dependencies

```bash
# From project root, with .venv activated
pip install -r requirements-aws.txt
```

### Environment variables (add to `.env`, never commit to git)

```bash
# S3 data lake
export S3_BUCKET=my-customer360-datalake    # replace with your bucket name
export AWS_DEFAULT_REGION=us-east-1

# Redshift Serverless (Option A)
export REDSHIFT_HOST=<workgroup>.<account>.us-east-1.redshift-serverless.amazonaws.com
export REDSHIFT_USER=awsuser
export REDSHIFT_PASSWORD=<strong-password>
export REDSHIFT_DBNAME=dev

# Athena (Option B)
export ATHENA_S3_STAGING_DIR=s3://${S3_BUCKET}/athena-results/
export ATHENA_DATABASE=customer360
```

---

## Step 1 — S3 Data Lake

### 1a. Create the bucket

```bash
# Create bucket (bucket names are globally unique — add your initials/account id)
aws s3 mb s3://${S3_BUCKET} --region ${AWS_DEFAULT_REGION}

# Block all public access (recommended)
aws s3api put-public-access-block \
  --bucket ${S3_BUCKET} \
  --public-access-block-configuration \
  "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true"

# Enable versioning (optional but good practice)
aws s3api put-bucket-versioning \
  --bucket ${S3_BUCKET} \
  --versioning-configuration Status=Enabled
```

### 1b. Upload Parquet files

First generate the local data, then push to S3:

```bash
# Generate fresh synthetic data
make generate

# Preview what will be uploaded (no actual upload)
python deploy/upload_to_s3.py --dry-run

# Upload latest file per source (mirrors the DuckDB loader — recommended)
python deploy/upload_to_s3.py --latest-only

# Upload all date-partitioned files (full history)
python deploy/upload_to_s3.py

# Skip files already in S3 with matching size
python deploy/upload_to_s3.py --skip-existing
```

### 1c. Verify the layout

```bash
aws s3 ls s3://${S3_BUCKET}/raw/ --recursive
# Expected output:
#   raw/billing/billing_transactions_20260411.parquet
#   raw/crm/crm_contacts_20260411.parquet
#   raw/events/app_events_20260411.parquet
#   raw/postgres_cdc/customers_20260411.parquet
#   raw/postgres_cdc/cdc_changes_20260411.parquet
```

### 1d. Add Makefile target (already in Makefile)

```bash
make s3-upload          # equivalent to python deploy/upload_to_s3.py --latest-only
make s3-upload-all      # all historical files
```

---

## Step 2 — Warehouse: Amazon Athena (Option B — recommended for evaluation)

Athena queries S3 Parquet directly — **no server to provision**. It uses the AWS Free Tier
generously (first 1 TB of query data per month is free for new accounts).

### 2a. Register tables in the Glue Data Catalog

```bash
# Create a Glue database
aws glue create-database \
  --database-input '{"Name": "customer360", "Description": "Customer 360 raw data lake"}'

# Create a crawler to infer schemas from S3 Parquet
aws glue create-crawler \
  --name customer360-raw-crawler \
  --role AWSGlueServiceRole \
  --database-name customer360 \
  --targets '{"S3Targets": [{"Path": "s3://'${S3_BUCKET}'/raw/"}]}' \
  --table-prefix raw_

# Run the crawler (takes ~1-2 min)
aws glue start-crawler --name customer360-raw-crawler

# Check status
aws glue get-crawler --name customer360-raw-crawler \
  --query "Crawler.State" --output text

# Verify tables were created
aws glue get-tables --database-name customer360 \
  --query "TableList[].Name" --output table
# Expected: raw_billing, raw_crm, raw_events, raw_postgres_cdc
```

### 2b. Run dbt against Athena

```bash
cd dbt_project

# Install Athena adapter
pip install dbt-athena-community>=1.7.0,<1.8.0

# Run transformations
ATHENA_S3_STAGING_DIR=s3://${S3_BUCKET}/athena-results/ \
ATHENA_DATABASE=customer360 \
  ../. venv/bin/dbt run --target athena --profiles-dir .

# Run tests
  ../. venv/bin/dbt test --target athena --profiles-dir .
```

> **Note:** The same 14 models and 66 tests work against Athena without SQL changes.
> DuckDB-specific functions (`current_date`, `date_diff`, `strptime`) have direct
> Athena/Presto equivalents — see the migration notes at the end of this document.

---

## Step 3 — Warehouse: Amazon Redshift Serverless (Option A)

Redshift Serverless scales to zero between queries and bills per RPU-hour.
It supports standard PostgreSQL-compatible SQL used by dbt.

### 3a. Create a Redshift Serverless namespace and workgroup

```bash
# Create namespace (holds databases and users)
aws redshift-serverless create-namespace \
  --namespace-name customer360 \
  --admin-username awsuser \
  --admin-user-password "${REDSHIFT_PASSWORD}" \
  --db-name dev

# Create workgroup (compute capacity) — 8 RPU is the minimum
aws redshift-serverless create-workgroup \
  --workgroup-name customer360-wg \
  --namespace-name customer360 \
  --base-capacity 8 \
  --publicly-accessible    # remove this flag for production VPC setups

# Get the endpoint
aws redshift-serverless get-workgroup \
  --workgroup-name customer360-wg \
  --query "workgroup.endpoint.address" --output text
# e.g.: customer360-wg.<account>.us-east-1.redshift-serverless.amazonaws.com
```

### 3b. Load raw data from S3 into Redshift

```bash
# Connect via psql or the Redshift Query Editor in the AWS Console
# Then run COPY commands to load from S3:

CREATE SCHEMA IF NOT EXISTS raw;

COPY raw.customers
FROM 's3://${S3_BUCKET}/raw/postgres_cdc/customers_20260411.parquet'
IAM_ROLE 'arn:aws:iam::<account>:role/RedshiftS3ReadRole'
FORMAT AS PARQUET;

COPY raw.crm_contacts
FROM 's3://${S3_BUCKET}/raw/crm/crm_contacts_20260411.parquet'
IAM_ROLE 'arn:aws:iam::<account>:role/RedshiftS3ReadRole'
FORMAT AS PARQUET;

COPY raw.billing_transactions
FROM 's3://${S3_BUCKET}/raw/billing/billing_transactions_20260411.parquet'
IAM_ROLE 'arn:aws:iam::<account>:role/RedshiftS3ReadRole'
FORMAT AS PARQUET;

COPY raw.app_events
FROM 's3://${S3_BUCKET}/raw/events/app_events_20260411.parquet'
IAM_ROLE 'arn:aws:iam::<account>:role/RedshiftS3ReadRole'
FORMAT AS PARQUET;
```

### 3c. Run dbt against Redshift

```bash
cd dbt_project

pip install dbt-redshift>=1.7.0,<1.8.0

REDSHIFT_HOST=<endpoint> \
REDSHIFT_USER=awsuser \
REDSHIFT_PASSWORD=<password> \
  ../.venv/bin/dbt run --target redshift_serverless --profiles-dir .
```

---

## Step 4 — Orchestration: Amazon MWAA

MWAA runs the same `customer360_pipeline.py` DAG without modification.

### 4a. Prerequisites

```bash
# Create an S3 bucket for MWAA (can reuse the data lake bucket with a dags/ prefix)
aws s3 cp airflow/dags/customer360_pipeline.py \
  s3://${S3_BUCKET}/mwaa/dags/customer360_pipeline.py

# Create a requirements file for MWAA
cat > /tmp/mwaa_requirements.txt << 'EOF'
dbt-core==1.7.9
dbt-redshift>=1.7.0,<1.8.0
boto3>=1.34.0
xgboost==2.0.3
scikit-learn==1.4.1.post1
shap>=0.43.0,<0.46
pandas==2.2.1
pyarrow==15.0.2
joblib>=1.3.0
EOF

aws s3 cp /tmp/mwaa_requirements.txt \
  s3://${S3_BUCKET}/mwaa/requirements.txt
```

### 4b. Create the MWAA environment (via Console or CLI)

```bash
aws mwaa create-environment \
  --name customer360-airflow \
  --airflow-version "2.10.2" \
  --source-bucket-arn "arn:aws:s3:::${S3_BUCKET}" \
  --dag-s3-path "mwaa/dags" \
  --requirements-s3-path "mwaa/requirements.txt" \
  --execution-role-arn "arn:aws:iam::<account>:role/MWAAExecutionRole" \
  --network-configuration "SubnetIds=<subnet-id>,SecurityGroupIds=<sg-id>" \
  --max-workers 2 \
  --min-workers 1
```

> **Note:** MWAA is **not free tier** — minimum cost is ~$0.49/hour for the environment
> plus worker costs. For a course evaluation, consider running Airflow locally or on
> a t3.small EC2 instance instead (see Section 5).

---

## Step 5 — Cost-Aware Evaluation Tips

| Service | Free Tier | Estimated cost for this project |
|---|---|---|
| S3 | 5 GB free, 20K GET, 2K PUT/mo | ~$0.00 (< 1 GB total) |
| Athena | 1 TB queries free (new account 12 mo) | ~$0.00 for < 100 queries |
| Redshift Serverless | No free tier | ~$0.36/RPU-hour × 8 RPU = ~$2.88/hr |
| MWAA | No free tier | ~$0.49/hr minimum |
| EC2 t2.micro | 750 hrs/mo free (12 mo) | $0.00 |
| SageMaker Studio Lab | Free (limited) | $0.00 |

**Recommended for a course evaluation:**
1. Use **S3** for the data lake (free)
2. Use **Athena** as the warehouse (free tier is ample for 500 customers / 228K events)
3. Run Airflow on a **free-tier EC2 t2.micro** instead of MWAA
4. Demo the Streamlit dashboard on **Streamlit Community Cloud** (free)

---

## Step 6 — Dashboard Deployment (Streamlit Community Cloud)

The simplest zero-cost option for demo purposes:

1. Push the project to a public GitHub repo (with `warehouse/*.duckdb` excluded via `.gitignore`)
2. Go to [share.streamlit.io](https://share.streamlit.io) → New app → connect the repo
3. Set `dashboard/app.py` as the main file
4. Add `DB_PATH` as a secret pointing to a pre-loaded DuckDB file stored in the repo
   (or connect to Redshift via env secrets)

For a persistent cloud dashboard connected to Redshift:

```bash
# Modify dashboard/app.py to read DB_PATH or REDSHIFT_* from st.secrets
# (Streamlit Secrets management encrypts these at rest)
```

---

## SQL Dialect Differences: DuckDB → Redshift/Athena

Most dbt model SQL is ANSI-compatible. The table below covers the handful of
DuckDB-specific expressions used in this project:

| DuckDB | Redshift equivalent | Athena (Presto) equivalent |
|---|---|---|
| `current_date` | `current_date` ✅ | `current_date` ✅ |
| `date_diff('day', a, b)` | `datediff('day', a, b)` | `date_diff('day', a, b)` ✅ |
| `strptime(col, fmt)` | `to_timestamp(col, fmt)` | `date_parse(col, fmt)` |
| `epoch_ms(ts)` | `(extract(epoch from ts) * 1000)::bigint` | `to_unixtime(ts) * 1000` |
| `LIST_AGG` / arrays | not available | `array_agg` |
| `STRUCT` / `MAP` types | `SUPER` type | native `MAP`/`ROW` |
| `read_parquet([...])` | Redshift COPY + tables | Glue Catalog tables |

> The models in this project use only `current_date` and `date_diff` from the
> DuckDB-specific set. Both have direct equivalents in Redshift and Athena,
> making migration straightforward.

---

## Makefile Targets (added)

```makefile
s3-upload         # Upload latest Parquet per source to S3 (python deploy/upload_to_s3.py --latest-only)
s3-upload-all     # Upload all historical Parquet files
s3-dry-run        # Preview S3 upload without uploading
dbt-redshift      # Run dbt against Redshift Serverless
dbt-athena        # Run dbt against Amazon Athena
```

---

## Quick-Start Checklist

```
[ ] aws configure                                  # set up credentials
[ ] export S3_BUCKET=my-customer360-datalake
[ ] aws s3 mb s3://${S3_BUCKET}
[ ] make generate                                  # generate synthetic data locally
[ ] python deploy/upload_to_s3.py --latest-only   # push to S3
[ ] aws glue start-crawler --name customer360-raw-crawler  # (Athena path)
[ ] dbt run --target athena --profiles-dir .       # transform in cloud
[ ] dbt test --target athena --profiles-dir .      # 66 tests in cloud
[ ] python ml/train_churn_model.py                 # train (local or EC2)
[ ] python ml/score_churn.py                       # score (local or EC2)
```
