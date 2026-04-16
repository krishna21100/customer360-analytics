"""
Load raw Parquet files from data_lake/raw/ into DuckDB raw schema tables.
Idempotent: drops and recreates tables on each run.
"""

import os
import glob

import duckdb

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)

DB_PATH = os.path.join(PROJECT_ROOT, "warehouse", "customer360.duckdb")
DATA_LAKE = os.path.join(PROJECT_ROOT, "data_lake", "raw")


def get_parquet_glob(subdir, exclude_patterns=None):
    """Return the single most-recently-modified Parquet file in subdir.

    Each pipeline run regenerates date-stamped files (e.g. customers_20260410.parquet).
    Loading all files would union old and new snapshots, creating duplicate primary keys.
    Taking only the latest file keeps the warehouse idempotent across re-runs.
    """
    pattern = os.path.join(DATA_LAKE, subdir, "*.parquet")
    files = sorted(glob.glob(pattern), key=os.path.getmtime)
    if exclude_patterns:
        files = [
            f for f in files
            if not any(ex in os.path.basename(f) for ex in exclude_patterns)
        ]
    return [files[-1]] if files else []


def load_table(con, table_name, parquet_files):
    """Drop and recreate raw.<table_name> from the given list of Parquet files."""
    if not parquet_files:
        print(f"  WARNING: No parquet files found for {table_name}")
        return

    # Build a UNION ALL query across all matching parquet files
    file_list = ", ".join(f"'{f}'" for f in parquet_files)
    con.execute(f"DROP TABLE IF EXISTS raw.{table_name}")
    con.execute(
        f"CREATE TABLE raw.{table_name} AS SELECT * FROM read_parquet([{file_list}])"
    )
    count = con.execute(f"SELECT COUNT(*) FROM raw.{table_name}").fetchone()[0]
    print(f"  Loaded raw.{table_name}: {count} rows from {len(parquet_files)} file(s)")


def main():
    """Load the latest Parquet snapshot for each source table into DuckDB's raw schema."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    print(f"Connecting to DuckDB at: {DB_PATH}")

    con = duckdb.connect(DB_PATH)

    # Create raw schema
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")

    # Load customers (postgres_cdc, exclude cdc_changes files)
    customers_files = get_parquet_glob("postgres_cdc", exclude_patterns=["cdc_changes"])
    load_table(con, "customers", customers_files)

    # Load crm_contacts (crm, exclude api_pull files)
    crm_files = get_parquet_glob("crm", exclude_patterns=["api_pull"])
    load_table(con, "crm_contacts", crm_files)

    # Load billing_transactions
    billing_files = get_parquet_glob("billing")
    load_table(con, "billing_transactions", billing_files)

    # Load app_events
    events_files = get_parquet_glob("events")
    load_table(con, "app_events", events_files)

    print("\nAll tables loaded successfully!")

    # Print summary
    for table in ["customers", "crm_contacts", "billing_transactions", "app_events"]:
        try:
            count = con.execute(f"SELECT COUNT(*) FROM raw.{table}").fetchone()[0]
            print(f"  raw.{table}: {count} rows")
        except Exception as e:
            print(f"  raw.{table}: ERROR - {e}")

    con.close()


if __name__ == "__main__":
    main()
