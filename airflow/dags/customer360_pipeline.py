"""
Customer 360 + Churn Analytics — Airflow Pipeline
==================================================
Schedule : daily at 02:00 UTC
Task groups:
  ingest     → cdc_ingest || api_ingest (parallel)
  warehouse  → load_to_warehouse
  transform  → dbt_run_staging → dbt_run_intermediate → dbt_run_core → dbt_run_marts
  quality    → dbt_test
  ml         → ml_train → ml_score

Every task carries retries=2 (5-minute delay) inherited from default_args.
"""

import os
from datetime import datetime, timedelta
from pathlib import Path

from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.utils.task_group import TaskGroup

# ---------------------------------------------------------------------------
# Paths — derived from this file's location so no hardcoded absolute paths.
# DAG is at  <project_root>/airflow/dags/customer360_pipeline.py
# Allow override via CUSTOMER360_PROJECT_ROOT env var for non-standard layouts.
# ---------------------------------------------------------------------------
_dag_dir     = Path(__file__).parent          # .../airflow/dags
_airflow_dir = _dag_dir.parent                # .../airflow
PROJECT_ROOT = str(
    os.environ.get("CUSTOMER360_PROJECT_ROOT") or _airflow_dir.parent
)
VENV_PYTHON  = f"{PROJECT_ROOT}/.venv/bin/python"
DBT_BIN      = f"{PROJECT_ROOT}/.venv/bin/dbt"
DBT_PROJECT  = f"{PROJECT_ROOT}/dbt_project"
DBT_ENV      = {"PROJECT_ROOT": PROJECT_ROOT}

# ---------------------------------------------------------------------------
# Default args — retries=2 applied to every task
# ---------------------------------------------------------------------------
default_args = {
    "owner":            "data-engineering",
    "depends_on_past":  False,
    "email_on_failure": False,
    "retries":          2,
    "retry_delay":      timedelta(minutes=5),
}

# ---------------------------------------------------------------------------
# DAG definition
# ---------------------------------------------------------------------------
with DAG(
    dag_id="customer360_pipeline",
    default_args=default_args,
    description="Customer 360 + Churn Analytics end-to-end pipeline",
    schedule_interval="0 2 * * *",   # Daily at 02:00 UTC
    start_date=datetime(2024, 1, 1),
    catchup=False,
    max_active_runs=1,
    tags=["customer360", "churn", "dea"],
) as dag:

    # -----------------------------------------------------------------------
    # Group 1 — Ingest (CDC + API in parallel)
    # -----------------------------------------------------------------------
    with TaskGroup("ingest", tooltip="Ingest CDC events and CRM API data") as ingest_group:

        ingest_cdc = BashOperator(
            task_id="ingest_cdc",
            bash_command=f"{VENV_PYTHON} {PROJECT_ROOT}/ingestion/cdc_simulator.py",
        )

        ingest_api = BashOperator(
            task_id="ingest_api",
            bash_command=f"{VENV_PYTHON} {PROJECT_ROOT}/ingestion/api_simulator.py",
        )

        # Both tasks run in parallel (no dependency between them)

    # -----------------------------------------------------------------------
    # Group 2 — Warehouse load
    # -----------------------------------------------------------------------
    with TaskGroup("warehouse", tooltip="Load raw Parquet files into DuckDB raw schema") as warehouse_group:

        load_to_warehouse = BashOperator(
            task_id="load_to_warehouse",
            bash_command=f"{VENV_PYTHON} {PROJECT_ROOT}/loaders/load_to_duckdb.py",
        )

    # -----------------------------------------------------------------------
    # Group 3 — dbt transform (staging → intermediate → core → marts)
    # -----------------------------------------------------------------------
    with TaskGroup("transform", tooltip="dbt layered transformations") as transform_group:

        dbt_run_staging = BashOperator(
            task_id="dbt_run_staging",
            bash_command=(
                f"cd {DBT_PROJECT} && "
                f"{DBT_BIN} run --select staging --profiles-dir ."
            ),
            env=DBT_ENV,
        )

        dbt_run_intermediate = BashOperator(
            task_id="dbt_run_intermediate",
            bash_command=(
                f"cd {DBT_PROJECT} && "
                f"{DBT_BIN} run --select intermediate --profiles-dir ."
            ),
            env=DBT_ENV,
        )

        dbt_run_core = BashOperator(
            task_id="dbt_run_core",
            bash_command=(
                f"cd {DBT_PROJECT} && "
                f"{DBT_BIN} run --select core --profiles-dir ."
            ),
            env=DBT_ENV,
        )

        dbt_run_marts = BashOperator(
            task_id="dbt_run_marts",
            bash_command=(
                f"cd {DBT_PROJECT} && "
                f"{DBT_BIN} run --select marts --profiles-dir ."
            ),
            env=DBT_ENV,
        )

        # Sequential within the group
        dbt_run_staging >> dbt_run_intermediate >> dbt_run_core >> dbt_run_marts

    # -----------------------------------------------------------------------
    # Group 4 — Data quality gate
    # -----------------------------------------------------------------------
    with TaskGroup("quality", tooltip="dbt tests — pipeline halts on failure") as quality_group:

        dbt_test = BashOperator(
            task_id="dbt_test",
            bash_command=(
                f"cd {DBT_PROJECT} && "
                f"{DBT_BIN} test --profiles-dir ."
            ),
            env=DBT_ENV,
        )

    # -----------------------------------------------------------------------
    # Group 5 — ML (train then score)
    # -----------------------------------------------------------------------
    with TaskGroup("ml", tooltip="XGBoost churn model train and batch score") as ml_group:

        ml_train = BashOperator(
            task_id="ml_train",
            bash_command=f"{VENV_PYTHON} {PROJECT_ROOT}/ml/train_churn_model.py",
        )

        ml_score = BashOperator(
            task_id="ml_score",
            bash_command=f"{VENV_PYTHON} {PROJECT_ROOT}/ml/score_churn.py",
        )

        # Sequential: must train before scoring
        ml_train >> ml_score

    # -----------------------------------------------------------------------
    # Cross-group dependencies
    # -----------------------------------------------------------------------
    ingest_group >> warehouse_group >> transform_group >> quality_group >> ml_group
