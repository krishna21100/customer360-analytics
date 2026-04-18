PROJECT_ROOT := $(shell pwd)
PYTHON       := $(PROJECT_ROOT)/.venv/bin/python
PIP          := $(PROJECT_ROOT)/.venv/bin/pip
DBT          := $(PROJECT_ROOT)/.venv/bin/dbt
DBT_DIR      := $(PROJECT_ROOT)/dbt_project

.PHONY: all setup airflow-setup generate generate-and-upload load dbt-run dbt-test dbt-docs \
        ml ml-train ml-score dashboard \
        aws-setup s3-upload s3-upload-all s3-dry-run dbt-redshift dbt-athena \
        athena-setup dbt-prod ml-cloud dashboard-cloud cloud-run \
        clean

# ---------------------------------------------------------------------------
# Full pipeline
# ---------------------------------------------------------------------------
all: setup generate load dbt-run dbt-test ml

# ---------------------------------------------------------------------------
# Environment setup
# ---------------------------------------------------------------------------
setup:
	python3 -m venv .venv
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements.txt
	mkdir -p warehouse data_lake/output ml/models

# Airflow has its own isolated venv to avoid sqlparse conflicts with dbt
airflow-setup:
	bash airflow/setup_airflow.sh

# ---------------------------------------------------------------------------
# Data ingestion
# ---------------------------------------------------------------------------
generate:
	$(PYTHON) data_generation/generate_data.py
	$(PYTHON) ingestion/cdc_simulator.py
	$(PYTHON) ingestion/api_simulator.py

load:
	$(PYTHON) loaders/load_to_duckdb.py

# ---------------------------------------------------------------------------
# dbt transformations
# ---------------------------------------------------------------------------
dbt-run:
	cd $(DBT_DIR) && PROJECT_ROOT=$(PROJECT_ROOT) $(DBT) run --profiles-dir .

dbt-test:
	cd $(DBT_DIR) && PROJECT_ROOT=$(PROJECT_ROOT) $(DBT) test --profiles-dir .

# Serves docs on port 8082 (8080 is reserved for Airflow UI)
dbt-docs:
	cd $(DBT_DIR) && PROJECT_ROOT=$(PROJECT_ROOT) $(DBT) docs generate --profiles-dir .
	cd $(DBT_DIR) && PROJECT_ROOT=$(PROJECT_ROOT) $(DBT) docs serve --profiles-dir . --port 8082

# ---------------------------------------------------------------------------
# Machine learning
# ---------------------------------------------------------------------------
ml: ml-train ml-score

ml-train:
	$(PYTHON) ml/train_churn_model.py

ml-score:
	$(PYTHON) ml/score_churn.py

# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
dashboard:
	PROJECT_ROOT=$(PROJECT_ROOT) $(PROJECT_ROOT)/.venv/bin/streamlit run dashboard/app.py

# ---------------------------------------------------------------------------
# AWS — S3 data lake upload (requires S3_BUCKET env var and pip install -r requirements-aws.txt)
# ---------------------------------------------------------------------------
aws-setup:
	$(PIP) install -r requirements-aws.txt

# Upload the latest Parquet file per source (mirrors DuckDB loader behaviour)
s3-upload:
	$(PYTHON) deploy/upload_to_s3.py --latest-only

# Upload all date-stamped historical files
s3-upload-all:
	$(PYTHON) deploy/upload_to_s3.py

# Preview what would be uploaded without touching S3
s3-dry-run:
	$(PYTHON) deploy/upload_to_s3.py --dry-run

# ---------------------------------------------------------------------------
# AWS — dbt cloud targets (requires pip install -r requirements-aws.txt)
# ---------------------------------------------------------------------------
dbt-redshift:
	cd $(DBT_DIR) && $(DBT) run --target redshift_serverless --profiles-dir .

dbt-athena:
	cd $(DBT_DIR) && $(DBT) run --target athena --profiles-dir .

# ---------------------------------------------------------------------------
# AWS cloud pipeline — Athena as the warehouse (free tier: S3 + Glue + Athena)
# ---------------------------------------------------------------------------
# Required env vars for the cloud pipeline:
#   S3_BUCKET            (default: customer360-krishna-datalake — used by upload_to_s3.py)
#   AWS_DEFAULT_REGION   (default: ap-south-1)
# Optional:
#   ATHENA_DATABASE      (default: customer360)
#   ATHENA_S3_STAGING_DIR (default: s3://<bucket>/dbt-staging/)

# Generate data locally, then push Parquet files to S3 raw zone.
generate-and-upload: generate s3-upload

# Create the Glue database + external tables pointing at s3://.../raw/
athena-setup:
	$(PYTHON) deploy/setup_athena.py

# Run dbt against Athena using the prod target
dbt-prod:
	cd $(DBT_DIR) && PROJECT_ROOT=$(PROJECT_ROOT) $(DBT) run --target prod --profiles-dir .

# ML training + scoring reading features from Athena (ATHENA_MODE=true)
ml-cloud:
	ATHENA_MODE=true $(PYTHON) ml/train_churn_model.py
	ATHENA_MODE=true $(PYTHON) ml/score_churn.py

# Streamlit dashboard reading from Athena
dashboard-cloud:
	ATHENA_MODE=true PROJECT_ROOT=$(PROJECT_ROOT) $(PROJECT_ROOT)/.venv/bin/streamlit run dashboard/app.py

# End-to-end cloud pipeline:
#   generate data → upload to S3 → Athena catalog setup → dbt (Athena) → ML → dashboard
cloud-run: generate-and-upload athena-setup dbt-prod ml-cloud dashboard-cloud

# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------
clean:
	rm -rf warehouse/*.duckdb
	rm -rf data_lake/raw/**/*.parquet
	rm -rf data_lake/output/*.parquet
	rm -rf ml/models/*.pkl ml/models/*.json ml/models/*.png
	rm -rf dbt_project/target
