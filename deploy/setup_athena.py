"""
Set up the Glue Data Catalog + Athena external tables that back the
dbt-athena prod target.

What this script does (all free-tier eligible: Glue catalog, Athena, S3):
  1. Ensures the Glue database `customer360` exists.
  2. Ensures the Athena S3 query-results bucket prefix exists.
  3. Runs CREATE EXTERNAL TABLE DDL via Athena for the four raw sources:
       - raw.customers              (s3://<bucket>/raw/postgres_cdc/customers_*.parquet)
       - raw.crm_contacts           (s3://<bucket>/raw/crm/crm_contacts_*.parquet)
       - raw.billing_transactions   (s3://<bucket>/raw/billing/billing_transactions_*.parquet)
       - raw.app_events             (s3://<bucket>/raw/events/app_events_*.parquet)

The external tables point at the S3 prefixes (not individual files), so
new date-stamped Parquet files show up automatically after each upload.

Usage:
    export AWS_DEFAULT_REGION=ap-south-1
    export S3_BUCKET=customer360-krishna-datalake
    python deploy/setup_athena.py
    python deploy/setup_athena.py --drop-first   # drop tables before recreating
"""

import argparse
import os
import sys
import time

try:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
except ImportError:
    print("ERROR: boto3 is not installed.")
    print("Run: pip install -r requirements-aws.txt")
    sys.exit(1)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
DEFAULT_BUCKET   = "customer360-krishna-datalake"
DEFAULT_REGION   = "ap-south-1"
DATABASE_NAME    = "customer360"
ATHENA_RESULTS_PREFIX = "athena-results/"

# source_subdir → (table_name, column DDL)
TABLES = {
    "postgres_cdc": (
        "customers",
        """
        customer_id      string,
        email            string,
        phone            string,
        first_name       string,
        last_name        string,
        plan_type        string,
        region           string,
        city             string,
        is_active        boolean,
        churned_at       timestamp,
        created_at       timestamp,
        updated_at       timestamp,
        loaded_at        timestamp,
        source_system    string
        """,
    ),
    "crm": (
        "crm_contacts",
        """
        contact_id        string,
        customer_id       string,
        full_name         string,
        email             string,
        company           string,
        job_title         string,
        lead_source       string,
        lead_status       string,
        last_contact_date timestamp,
        notes             string,
        loaded_at         timestamp,
        source_system     string
        """,
    ),
    "billing": (
        "billing_transactions",
        """
        transaction_id       string,
        customer_id          string,
        amount               double,
        currency             string,
        status               string,
        plan_type            string,
        payment_method       string,
        billing_period_start timestamp,
        billing_period_end   timestamp,
        created_at           timestamp,
        loaded_at            timestamp,
        source_system        string
        """,
    ),
    "events": (
        "app_events",
        """
        event_id        string,
        customer_id     string,
        event_type      string,
        event_name      string,
        properties      string,
        session_id      string,
        user_agent      string,
        ip_address      string,
        event_timestamp timestamp,
        loaded_at       timestamp,
        source_system   string
        """,
    ),
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def get_config() -> tuple[str, str]:
    """Resolve (bucket, region) from env vars with sane defaults."""
    bucket = os.environ.get("S3_BUCKET", DEFAULT_BUCKET).strip()
    region = os.environ.get("AWS_DEFAULT_REGION", DEFAULT_REGION).strip()
    if not bucket:
        print("ERROR: S3_BUCKET not set and no default available.")
        sys.exit(1)
    return bucket, region


def ensure_glue_database(glue_client, db_name: str) -> None:
    """Create the Glue database if it does not already exist."""
    try:
        glue_client.get_database(Name=db_name)
        print(f"  [ok]     Glue database '{db_name}' already exists")
    except glue_client.exceptions.EntityNotFoundException:
        glue_client.create_database(
            DatabaseInput={
                "Name": db_name,
                "Description": "Customer 360 analytics — Athena-backed warehouse",
            }
        )
        print(f"  [create] Glue database '{db_name}' created")


def ensure_results_prefix(s3_client, bucket: str, prefix: str) -> None:
    """Write a zero-byte marker so the Athena results prefix exists."""
    key = prefix if prefix.endswith("/") else prefix + "/"
    try:
        s3_client.put_object(Bucket=bucket, Key=key, Body=b"")
        print(f"  [ok]     Athena results location: s3://{bucket}/{key}")
    except ClientError as exc:
        print(f"  WARNING: could not pre-create {key}: {exc}")


def run_athena_query(athena_client, sql: str, database: str, output_location: str) -> str:
    """Submit a query to Athena and block until it reaches a terminal state."""
    resp = athena_client.start_query_execution(
        QueryString=sql,
        QueryExecutionContext={"Database": database},
        ResultConfiguration={"OutputLocation": output_location},
    )
    qid = resp["QueryExecutionId"]

    while True:
        status = athena_client.get_query_execution(QueryExecutionId=qid)
        state = status["QueryExecution"]["Status"]["State"]
        if state in ("SUCCEEDED", "FAILED", "CANCELLED"):
            if state != "SUCCEEDED":
                reason = status["QueryExecution"]["Status"].get("StateChangeReason", "")
                raise RuntimeError(f"Athena query {state}: {reason}\nSQL:\n{sql}")
            return qid
        time.sleep(1)


def build_create_ddl(table: str, columns_ddl: str, s3_location: str) -> str:
    """Generate CREATE EXTERNAL TABLE DDL for a Parquet-backed S3 prefix."""
    return f"""
    CREATE EXTERNAL TABLE IF NOT EXISTS {DATABASE_NAME}.{table} (
        {columns_ddl.strip().rstrip(',')}
    )
    STORED AS PARQUET
    LOCATION '{s3_location}'
    TBLPROPERTIES (
        'parquet.compression' = 'SNAPPY',
        'has_encrypted_data'  = 'false'
    )
    """


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    """Create Glue DB and external tables pointing at the S3 raw prefixes."""
    parser = argparse.ArgumentParser(description="Set up Athena / Glue catalog for Customer 360.")
    parser.add_argument(
        "--drop-first",
        action="store_true",
        help="DROP each external table before recreating it (safe: external data is unaffected).",
    )
    args = parser.parse_args()

    bucket, region = get_config()
    output_location = f"s3://{bucket}/{ATHENA_RESULTS_PREFIX}"

    print("Customer 360 → Athena / Glue setup")
    print(f"  Bucket          : s3://{bucket}")
    print(f"  Region          : {region}")
    print(f"  Glue database   : {DATABASE_NAME}")
    print(f"  Athena results  : {output_location}")
    print()

    try:
        glue   = boto3.client("glue",   region_name=region)
        athena = boto3.client("athena", region_name=region)
        s3     = boto3.client("s3",     region_name=region)
    except (BotoCoreError, NoCredentialsError) as exc:
        print(f"ERROR: Could not initialise AWS clients: {exc}")
        sys.exit(1)

    # 1. Database
    ensure_glue_database(glue, DATABASE_NAME)

    # 2. Athena results prefix
    ensure_results_prefix(s3, bucket, ATHENA_RESULTS_PREFIX)

    # 3. External tables
    print("\nCreating external tables:")
    for source_dir, (table, columns_ddl) in TABLES.items():
        s3_location = f"s3://{bucket}/raw/{source_dir}/"

        if args.drop_first:
            drop_sql = f"DROP TABLE IF EXISTS {DATABASE_NAME}.{table}"
            try:
                run_athena_query(athena, drop_sql, DATABASE_NAME, output_location)
                print(f"  [drop]   {DATABASE_NAME}.{table}")
            except RuntimeError as exc:
                print(f"  WARNING: DROP failed for {table}: {exc}")

        ddl = build_create_ddl(table, columns_ddl, s3_location)
        try:
            run_athena_query(athena, ddl, DATABASE_NAME, output_location)
            print(f"  [ok]     {DATABASE_NAME}.{table}  →  {s3_location}")
        except RuntimeError as exc:
            print(f"  ERROR:   {table}: {exc}")
            sys.exit(1)

    print("\nDone. Verify with:")
    print(f"  aws athena start-query-execution --query-string 'SHOW TABLES IN {DATABASE_NAME}' \\")
    print(f"      --query-execution-context Database={DATABASE_NAME} \\")
    print(f"      --result-configuration OutputLocation={output_location}")


if __name__ == "__main__":
    main()
