#!/usr/bin/env bash
# =============================================================================
# Customer 360 — Airflow Setup Script
# Apache Airflow 2.10.2 in an isolated venv (avoids sqlparse conflict with dbt)
# Compatible with Python 3.12
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

AIRFLOW_VENV="${PROJECT_ROOT}/.venv-airflow"
AIRFLOW_HOME="${SCRIPT_DIR}"
AIRFLOW_VERSION="2.10.2"
PYTHON_BIN="$(which python3)"
PYTHON_VERSION="$($PYTHON_BIN -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"

CONSTRAINT_URL="https://raw.githubusercontent.com/apache/airflow/constraints-${AIRFLOW_VERSION}/constraints-${PYTHON_VERSION}.txt"

echo "============================================================"
echo "  Customer 360 — Airflow Setup"
echo "============================================================"
echo "  Project root : ${PROJECT_ROOT}"
echo "  Airflow home : ${AIRFLOW_HOME}"
echo "  Venv path    : ${AIRFLOW_VENV}"
echo "  Python       : ${PYTHON_BIN} (${PYTHON_VERSION})"
echo "  Airflow ver  : ${AIRFLOW_VERSION}"
echo "  Constraints  : ${CONSTRAINT_URL}"
echo "============================================================"

# --- 1. Create isolated virtualenv -------------------------------------------
if [ ! -d "${AIRFLOW_VENV}" ]; then
    echo ""
    echo "[1/5] Creating isolated virtualenv at ${AIRFLOW_VENV}..."
    "${PYTHON_BIN}" -m venv "${AIRFLOW_VENV}"
else
    echo ""
    echo "[1/5] Virtualenv already exists — skipping creation."
fi

AIRFLOW_PIP="${AIRFLOW_VENV}/bin/pip"
AIRFLOW_BIN="${AIRFLOW_VENV}/bin/airflow"

# --- 2. Install Airflow with pinned constraints --------------------------------
echo ""
echo "[2/5] Installing Apache Airflow ${AIRFLOW_VERSION} (constraints-${PYTHON_VERSION})..."
"${AIRFLOW_PIP}" install --quiet --upgrade pip setuptools wheel
"${AIRFLOW_PIP}" install \
    "apache-airflow==${AIRFLOW_VERSION}" \
    --constraint "${CONSTRAINT_URL}"

# Install common providers used in the DAG
echo ""
echo "      Installing providers (http, common.sql)..."
"${AIRFLOW_PIP}" install \
    "apache-airflow-providers-http" \
    "apache-airflow-providers-common-sql" \
    --constraint "${CONSTRAINT_URL}" \
    --quiet

# --- 3. Configure AIRFLOW_HOME and initialise the metadata DB -----------------
echo ""
echo "[3/5] Initialising Airflow metadata database (SQLite)..."
export AIRFLOW_HOME="${AIRFLOW_HOME}"

# Silence upgrade nags
export AIRFLOW__CORE__LOAD_EXAMPLES=False
export AIRFLOW__CORE__DAGS_FOLDER="${AIRFLOW_HOME}/dags"
export AIRFLOW__LOGGING__BASE_LOG_FOLDER="${AIRFLOW_HOME}/logs"
export AIRFLOW__DATABASE__SQL_ALCHEMY_CONN="sqlite:///${AIRFLOW_HOME}/airflow.db"

"${AIRFLOW_BIN}" db migrate 2>/dev/null || "${AIRFLOW_BIN}" db init

# --- 4. Create admin user (idempotent) ----------------------------------------
echo ""
echo "[4/5] Creating admin user (admin / admin)..."
"${AIRFLOW_BIN}" users create \
    --username admin \
    --firstname Admin \
    --lastname User \
    --role Admin \
    --email admin@customer360.local \
    --password admin 2>/dev/null \
    && echo "      Admin user created." \
    || echo "      Admin user already exists — skipping."

# --- 5. Validate DAG parses without errors ------------------------------------
echo ""
echo "[5/5] Validating DAG syntax..."
DAGFILE="${AIRFLOW_HOME}/dags/customer360_pipeline.py"
if [ -f "${DAGFILE}" ]; then
    "${AIRFLOW_VENV}/bin/python" -c "
import sys, ast
with open('${DAGFILE}') as f:
    source = f.read()
try:
    ast.parse(source)
    print('      DAG syntax OK: customer360_pipeline.py')
except SyntaxError as e:
    print(f'      DAG syntax ERROR: {e}')
    sys.exit(1)
"
else
    echo "      DAG file not found at ${DAGFILE} — skipping check."
fi

echo ""
echo "============================================================"
echo "  Setup complete!"
echo "============================================================"
echo ""
echo "  Start Airflow (two terminals):"
echo ""
echo "    export AIRFLOW_HOME=${AIRFLOW_HOME}"
echo "    export AIRFLOW__CORE__LOAD_EXAMPLES=False"
echo "    export AIRFLOW__DATABASE__SQL_ALCHEMY_CONN='sqlite:///${AIRFLOW_HOME}/airflow.db'"
echo ""
echo "    # Terminal 1 — webserver"
echo "    source ${AIRFLOW_VENV}/bin/activate"
echo "    airflow webserver -p 8080"
echo ""
echo "    # Terminal 2 — scheduler"
echo "    source ${AIRFLOW_VENV}/bin/activate"
echo "    airflow scheduler"
echo ""
echo "  UI → http://localhost:8080  (admin / admin)"
echo "============================================================"
