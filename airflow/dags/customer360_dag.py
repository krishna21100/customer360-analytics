import os
from datetime import datetime, timedelta
from pathlib import Path

from airflow import DAG
from airflow.operators.bash import BashOperator  # noqa: F401 — resolved via .venv-airflow

# DAG is at <project_root>/airflow/dags/customer360_dag.py
_dag_dir     = Path(__file__).parent
_airflow_dir = _dag_dir.parent
PROJECT_ROOT = str(
    os.environ.get("CUSTOMER360_PROJECT_ROOT") or _airflow_dir.parent
)
VENV_PYTHON = f"{PROJECT_ROOT}/.venv/bin/python"
DBT_PROJECT = f"{PROJECT_ROOT}/dbt_project"

default_args = {
    'owner': 'data-engineering',
    'depends_on_past': False,
    'email_on_failure': False,
    'retries': 1,
    'retry_delay': timedelta(minutes=5),
}

with DAG(
    dag_id='customer360_pipeline',
    default_args=default_args,
    description='Customer 360 + Churn Analytics Pipeline',
    schedule_interval='0 2 * * *',  # Daily at 2am
    start_date=datetime(2024, 1, 1),
    catchup=False,
    tags=['customer360', 'dea'],
) as dag:

    generate_data = BashOperator(
        task_id='generate_sample_data',
        bash_command=f'{VENV_PYTHON} {PROJECT_ROOT}/data_generation/generate_data.py',
    )

    cdc_ingest = BashOperator(
        task_id='cdc_simulator',
        bash_command=f'{VENV_PYTHON} {PROJECT_ROOT}/ingestion/cdc_simulator.py',
    )

    api_ingest = BashOperator(
        task_id='api_simulator',
        bash_command=f'{VENV_PYTHON} {PROJECT_ROOT}/ingestion/api_simulator.py',
    )

    load_to_duckdb = BashOperator(
        task_id='load_raw_to_duckdb',
        bash_command=f'{VENV_PYTHON} {PROJECT_ROOT}/loaders/load_to_duckdb.py',
    )

    dbt_run = BashOperator(
        task_id='dbt_run',
        bash_command=f'cd {DBT_PROJECT} && {PROJECT_ROOT}/.venv/bin/dbt run --profiles-dir .',
        env={'PROJECT_ROOT': PROJECT_ROOT},
    )

    dbt_test = BashOperator(
        task_id='dbt_test',
        bash_command=f'cd {DBT_PROJECT} && {PROJECT_ROOT}/.venv/bin/dbt test --profiles-dir .',
        env={'PROJECT_ROOT': PROJECT_ROOT},
    )

    ml_train = BashOperator(
        task_id='ml_train_churn_model',
        bash_command=f'{VENV_PYTHON} {PROJECT_ROOT}/ml/train_churn_model.py',
    )

    ml_score = BashOperator(
        task_id='ml_score_churn',
        bash_command=f'{VENV_PYTHON} {PROJECT_ROOT}/ml/score_churn.py',
    )

    # DAG dependencies
    [generate_data, cdc_ingest, api_ingest] >> load_to_duckdb >> dbt_run >> dbt_test >> ml_train >> ml_score
