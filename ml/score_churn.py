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
    """Load feature columns and metadata from mart_customer_churn_features for batch scoring."""
    cols = ", ".join(
        ["customer_id", "customer_sk"] +
        NUMERIC_FEATURES + CATEGORICAL_FEATURES +
        ["churn_label"]
    )
    return con.execute(
        f"SELECT {cols} FROM main_marts.mart_customer_churn_features"
    ).df()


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

    print(f"Connecting to DuckDB at: {DB_PATH}")
    con = duckdb.connect(DB_PATH)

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
    con.close()


if __name__ == "__main__":
    main()
