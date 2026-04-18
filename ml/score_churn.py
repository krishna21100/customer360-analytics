"""
Score customers using the trained churn model.
Uses percentile-based risk thresholds saved during training.
Writes predictions back to DuckDB and exports to Parquet.
"""

import os
import json
from datetime import datetime

import duckdb
import joblib
import pandas as pd

# Cloud mode: read features from Athena when ATHENA_MODE=true
ATHENA_MODE = os.environ.get("ATHENA_MODE", "").lower() in ("1", "true", "yes")

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)

DB_PATH = os.path.join(PROJECT_ROOT, "warehouse", "customer360.duckdb")
MODEL_PATH = os.path.join(SCRIPT_DIR, "models", "churn_model.pkl")
FEATURE_NAMES_PATH = os.path.join(SCRIPT_DIR, "models", "feature_names.json")
THRESHOLDS_PATH = os.path.join(SCRIPT_DIR, "models", "risk_thresholds.json")
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "data_lake", "output")

TODAY = datetime.now().strftime("%Y%m%d")
OUTPUT_PARQUET = os.path.join(OUTPUT_DIR, f"churn_scores_{TODAY}.parquet")

NUMERIC_FEATURES = [
    "days_since_last_activity",
    "login_count_last_30d",
    "feature_use_last_30d",
    "login_count",
    "feature_use_count",
    "total_sessions",
    "total_events",
    "lifetime_value",
    "avg_transaction_amount",
    "total_transactions",
    "failed_payments",
    "failed_payment_rate",
    "account_age_days",
]

CATEGORICAL_FEATURES = ["plan_type", "region"]


def load_features(con):
    """Load feature columns and metadata from mart_customer_churn_features for batch scoring.

    Reads from Athena when ATHENA_MODE=true, otherwise from DuckDB.
    """
    cols = ", ".join(
        ["customer_id", "customer_sk"] +
        NUMERIC_FEATURES + CATEGORICAL_FEATURES +
        ["churn_label"]
    )
    if ATHENA_MODE:
        schema = os.environ.get("ATHENA_SCHEMA", "customer360")
        sql = f"SELECT {cols} FROM {schema}.mart_customer_churn_features"
        return pd.read_sql(sql, con)
    return con.execute(
        f"SELECT {cols} FROM main_marts.mart_customer_churn_features"
    ).df()


def open_warehouse():
    """Return a DuckDB or Athena connection for reading/writing churn scores."""
    if ATHENA_MODE:
        from pyathena import connect  # cloud-only dep
        region      = os.environ.get("AWS_DEFAULT_REGION", "ap-south-1")
        staging_dir = os.environ.get(
            "ATHENA_S3_STAGING_DIR",
            "s3://customer360-krishna-datalake/athena-results/",
        )
        schema      = os.environ.get("ATHENA_SCHEMA", "customer360")
        print(f"Connecting to Athena (region={region}, schema={schema})")
        return connect(s3_staging_dir=staging_dir, region_name=region, schema_name=schema)
    print(f"Connecting to DuckDB at: {DB_PATH}")
    return duckdb.connect(DB_PATH)


def write_scores_to_s3(scores_df: pd.DataFrame) -> None:
    """In Athena mode, upload scores Parquet to S3 so they are queryable.

    Key layout:
        s3://<bucket>/marts/churn_scores/churn_scores_YYYYMMDD.parquet

    We do NOT auto-create the external table here; re-run deploy/setup_athena.py
    (with a churn_scores entry) or query via Athena CTAS if you need that.
    """
    try:
        import boto3
    except ImportError:
        print("WARNING: boto3 not installed; skipping S3 upload of scores")
        return

    bucket = os.environ.get("S3_BUCKET", "customer360-krishna-datalake")
    region = os.environ.get("AWS_DEFAULT_REGION", "ap-south-1")
    key    = f"marts/churn_scores/churn_scores_{TODAY}.parquet"

    s3 = boto3.client("s3", region_name=region)
    s3.upload_file(Filename=OUTPUT_PARQUET, Bucket=bucket, Key=key)
    print(f"  Uploaded scores to s3://{bucket}/{key}")


def engineer_features(df, trained_feature_names):
    """OHE-encode categoricals and align columns to the training-time feature schema."""
    df = df.copy()
    for col in NUMERIC_FEATURES:
        df[col] = df[col].fillna(0)

    encoded_parts = [df[NUMERIC_FEATURES]]
    for cat in CATEGORICAL_FEATURES:
        dummies = pd.get_dummies(df[cat], prefix=cat, drop_first=False, dtype=int)
        encoded_parts.append(dummies)

    X = pd.concat(encoded_parts, axis=1)

    # Align columns to training schema
    for col in trained_feature_names:
        if col not in X.columns:
            X[col] = 0
    X = X[trained_feature_names]
    return X


def assign_risk_bucket(prob, thresholds):
    """Map a churn probability to 'High', 'Medium', or 'Low' using percentile thresholds."""
    if prob >= thresholds["high"]:
        return "High"
    elif prob >= thresholds["low"]:
        return "Medium"
    else:
        return "Low"


def main():
    """Score all customers, write predictions to DuckDB marts.churn_scores, and export Parquet."""
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    print(f"Loading model from: {MODEL_PATH}")
    model = joblib.load(MODEL_PATH)

    with open(FEATURE_NAMES_PATH) as f:
        trained_feature_names = json.load(f)

    with open(THRESHOLDS_PATH) as f:
        thresholds = json.load(f)

    print(f"Risk thresholds: Low < {thresholds['low']:.3f}, "
          f"Medium [{thresholds['low']:.3f}, {thresholds['high']:.3f}), "
          f"High >= {thresholds['high']:.3f}")

    con = open_warehouse()

    print("Loading features for scoring...")
    df = load_features(con)
    print(f"  Scoring {len(df)} customers")

    X = engineer_features(df, trained_feature_names)
    churn_probability = model.predict_proba(X)[:, 1]
    risk_bucket = [assign_risk_bucket(p, thresholds) for p in churn_probability]

    now = datetime.now()
    scores_df = pd.DataFrame({
        "customer_id": df["customer_id"].values,
        "customer_sk": df["customer_sk"].values,
        "days_since_last_activity": df["days_since_last_activity"].values,
        "login_count_last_30d": df["login_count_last_30d"].values,
        "failed_payments": df["failed_payments"].values,
        "failed_payment_rate": df["failed_payment_rate"].values,
        "lifetime_value": df["lifetime_value"].values,
        "churn_label": df["churn_label"].values,
        "churn_probability": churn_probability,
        "risk_bucket": risk_bucket,
        "scored_at": now,
        "loaded_at": now,
        "source_system": "ml_churn_model",
    })

    if ATHENA_MODE:
        # Athena is read-only for external tables; persist scores to S3 Parquet
        # and let downstream consumers query via Athena externally.
        print("  ATHENA_MODE: skipping DuckDB write — scores will be pushed to S3")
    else:
        con.execute("CREATE SCHEMA IF NOT EXISTS marts")
        con.execute("DROP TABLE IF EXISTS marts.churn_scores")
        con.execute("CREATE TABLE marts.churn_scores AS SELECT * FROM scores_df")
        count = con.execute("SELECT COUNT(*) FROM marts.churn_scores").fetchone()[0]
        print(f"  Written {count} rows to marts.churn_scores in DuckDB")

    risk_counts = scores_df["risk_bucket"].value_counts()
    print("\nRisk Bucket Distribution:")
    for bucket in ["High", "Medium", "Low"]:
        cnt = risk_counts.get(bucket, 0)
        pct = cnt / len(scores_df) * 100
        print(f"  {bucket}: {cnt} ({pct:.1f}%)")

    scores_df.to_parquet(OUTPUT_PARQUET, index=False)
    print(f"\nScores saved to: {OUTPUT_PARQUET}")

    if ATHENA_MODE:
        write_scores_to_s3(scores_df)

    con.close()


if __name__ == "__main__":
    main()
