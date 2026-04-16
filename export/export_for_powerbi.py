#!/usr/bin/env python3
"""Export Customer 360 tables from DuckDB as CSV files and a single Excel workbook."""

import os
from pathlib import Path

import duckdb
import openpyxl

# -- paths ------------------------------------------------------------------
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
DB_PATH = PROJECT_ROOT / "warehouse" / "customer360.duckdb"
CSV_DIR = SCRIPT_DIR / "powerbi" / "csv"
EXCEL_PATH = SCRIPT_DIR / "powerbi" / "customer360_data.xlsx"

# -- tables to export (qualified name → friendly sheet / file name) ---------
TABLES = {
    "main_marts.mart_customer_360": "mart_customer_360",
    "main_marts.mart_churn_scores": "mart_churn_scores",
    "main_marts.mart_ltv_cohort": "mart_ltv_cohort",
    "main_marts.mart_customer_churn_features": "mart_customer_churn_features",
    "main_core.dim_customer": "dim_customer",
    "main_core.fct_transactions": "fct_transactions",
}


def main():
    CSV_DIR.mkdir(parents=True, exist_ok=True)
    EXCEL_PATH.parent.mkdir(parents=True, exist_ok=True)

    conn = duckdb.connect(str(DB_PATH), read_only=True)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)  # remove default empty sheet

    for qualified, name in TABLES.items():
        print(f"Exporting {qualified} ...")
        df = conn.execute(f"SELECT * FROM {qualified}").fetchdf()

        # Strip timezones – Excel/openpyxl does not support tz-aware datetimes
        for col in df.columns:
            if hasattr(df[col], "dt") and hasattr(df[col].dt, "tz") and df[col].dt.tz is not None:
                df[col] = df[col].dt.tz_localize(None)

        # CSV
        csv_path = CSV_DIR / f"{name}.csv"
        df.to_csv(csv_path, index=False)
        print(f"  → CSV  {csv_path}  ({len(df)} rows)")

        # Excel sheet
        ws = wb.create_sheet(title=name[:31])  # sheet names max 31 chars
        ws.append(list(df.columns))
        for row in df.itertuples(index=False, name=None):
            ws.append(list(row))
        print(f"  → Sheet '{ws.title}'")

    wb.save(EXCEL_PATH)
    print(f"\nExcel workbook saved to {EXCEL_PATH}")
    conn.close()
    print("Done.")


if __name__ == "__main__":
    main()
