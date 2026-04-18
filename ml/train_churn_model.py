"""
Train XGBoost churn prediction model.

Features: 13 numeric + plan_type/region OHE (up to 21 total columns).
Outputs:
  churn_model.pkl         — serialised XGBoost model
  feature_names.json      — ordered feature list used at inference
  risk_thresholds.json    — percentile-based Low/Medium/High boundaries
  feature_importance.png  — SHAP importance bar chart (top 10)
  roc_curve.png           — ROC curve with AUC annotation
  pr_curve.png            — Precision-Recall curve with AP annotation
  confusion_matrix.png    — Confusion matrix (absolute counts)
"""

import os
import json
import joblib

import duckdb
import numpy as np
import pandas as pd

# Cloud mode: read features from Athena instead of DuckDB when ATHENA_MODE=true
ATHENA_MODE = os.environ.get("ATHENA_MODE", "").lower() in ("1", "true", "yes")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import shap

from sklearn.model_selection import train_test_split, StratifiedKFold, cross_val_score
from sklearn.metrics import (
    classification_report,
    roc_auc_score,
    roc_curve,
    auc,
    precision_recall_curve,
    average_precision_score,
    confusion_matrix,
    ConfusionMatrixDisplay,
)
import xgboost as xgb

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
SCRIPT_DIR          = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT        = os.path.dirname(SCRIPT_DIR)

DB_PATH             = os.path.join(PROJECT_ROOT, "warehouse", "customer360.duckdb")
MODEL_DIR           = os.path.join(SCRIPT_DIR, "models")
MODEL_PATH          = os.path.join(MODEL_DIR, "churn_model.pkl")
FEATURE_NAMES_PATH  = os.path.join(MODEL_DIR, "feature_names.json")
THRESHOLDS_PATH     = os.path.join(MODEL_DIR, "risk_thresholds.json")
SHAP_PLOT_PATH      = os.path.join(MODEL_DIR, "feature_importance.png")
ROC_PLOT_PATH       = os.path.join(MODEL_DIR, "roc_curve.png")
PR_PLOT_PATH        = os.path.join(MODEL_DIR, "pr_curve.png")
CM_PLOT_PATH        = os.path.join(MODEL_DIR, "confusion_matrix.png")

# ---------------------------------------------------------------------------
# Feature schema
# ---------------------------------------------------------------------------
NUMERIC_FEATURES = [
    "days_since_last_activity",   # recency
    "login_count_last_30d",       # recency / frequency
    "feature_use_last_30d",       # recency / frequency
    "login_count",                # all-time frequency
    "feature_use_count",          # all-time frequency
    "total_sessions",             # frequency
    "total_events",               # frequency
    "lifetime_value",             # monetary
    "avg_transaction_amount",     # monetary
    "total_transactions",         # monetary
    "failed_payments",            # billing health (absolute)
    "failed_payment_rate",        # billing health (relative)
    "account_age_days",           # tenure
]

CATEGORICAL_FEATURES = ["plan_type", "region"]   # 3 + 5 = up to 8 OHE dummies
TARGET               = "churn_label"

PLOT_STYLE = {
    "figure.facecolor": "white",
    "axes.facecolor":   "white",
    "axes.spines.top":  False,
    "axes.spines.right": False,
    "font.size":        11,
}


# ---------------------------------------------------------------------------
# Data loading & feature engineering
# ---------------------------------------------------------------------------

def load_features(con) -> pd.DataFrame:
    """Load all churn feature columns from mart_customer_churn_features.

    In DuckDB mode, `con` is a DuckDB connection and the table is
    `main_marts.mart_customer_churn_features`. In Athena mode, `con` is a
    PyAthena connection and the table is `customer360.mart_customer_churn_features`.
    """
    cols = ", ".join(NUMERIC_FEATURES + CATEGORICAL_FEATURES + [TARGET, "customer_id"])
    if ATHENA_MODE:
        schema = os.environ.get("ATHENA_SCHEMA", "customer360")
        sql = f"SELECT {cols} FROM {schema}.mart_customer_churn_features"
        return pd.read_sql(sql, con)
    return con.execute(
        f"SELECT {cols} FROM main_marts.mart_customer_churn_features"
    ).df()


def open_warehouse():
    """Return a connection to DuckDB or Athena, depending on ATHENA_MODE."""
    if ATHENA_MODE:
        from pyathena import connect  # imported lazily — only needed in cloud mode
        region      = os.environ.get("AWS_DEFAULT_REGION", "ap-south-1")
        staging_dir = os.environ.get(
            "ATHENA_S3_STAGING_DIR",
            "s3://customer360-krishna-datalake/athena-results/",
        )
        schema      = os.environ.get("ATHENA_SCHEMA", "customer360")
        print(f"Connecting to Athena (region={region}, schema={schema})")
        return connect(s3_staging_dir=staging_dir, region_name=region, schema_name=schema)
    print(f"Connecting to DuckDB at: {DB_PATH}")
    return duckdb.connect(DB_PATH, read_only=True)


def engineer_features(df: pd.DataFrame):
    """Zero-fill nulls in numeric features and one-hot encode categoricals.

    Returns (X, feature_names) where X is the feature matrix ready for XGBoost.
    """
    df = df.copy()
    for col in NUMERIC_FEATURES:
        df[col] = df[col].fillna(0)

    encoded_parts = [df[NUMERIC_FEATURES]]
    feature_names = list(NUMERIC_FEATURES)

    for cat in CATEGORICAL_FEATURES:
        dummies = pd.get_dummies(df[cat], prefix=cat, drop_first=False, dtype=int)
        encoded_parts.append(dummies)
        feature_names.extend(dummies.columns.tolist())

    X = pd.concat(encoded_parts, axis=1)
    return X, feature_names


def compute_risk_thresholds(y_prob: np.ndarray) -> dict:
    """Percentile-based thresholds → 60% Low / 25% Medium / 15% High."""
    return {
        "low":  float(np.percentile(y_prob, 60)),
        "high": float(np.percentile(y_prob, 85)),
    }


# ---------------------------------------------------------------------------
# Plot helpers
# ---------------------------------------------------------------------------

def _apply_style():
    plt.rcParams.update(PLOT_STYLE)


def save_roc_curve(y_test, y_prob, path: str):
    """Plot and save the ROC curve; returns the AUC score."""
    fpr, tpr, _ = roc_curve(y_test, y_prob)
    roc_auc = auc(fpr, tpr)

    _apply_style()
    fig, ax = plt.subplots(figsize=(7, 6))
    ax.plot(fpr, tpr, color="#2563eb", lw=2,
            label=f"ROC curve (AUC = {roc_auc:.3f})")
    ax.plot([0, 1], [0, 1], color="#9ca3af", lw=1.5, linestyle="--",
            label="Random classifier")
    ax.set_xlabel("False Positive Rate")
    ax.set_ylabel("True Positive Rate")
    ax.set_title("ROC Curve — Churn Prediction Model", fontsize=13, pad=10)
    ax.legend(loc="lower right", frameon=False)
    ax.set_xlim([-0.01, 1.01])
    ax.set_ylim([-0.01, 1.05])
    fig.tight_layout()
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"ROC curve saved:        {path}  (AUC={roc_auc:.4f})")
    return roc_auc


def save_pr_curve(y_test, y_prob, path: str):
    """Plot and save the Precision-Recall curve with average precision annotation."""
    precision, recall, _ = precision_recall_curve(y_test, y_prob)
    ap = average_precision_score(y_test, y_prob)
    baseline = y_test.mean()

    _apply_style()
    fig, ax = plt.subplots(figsize=(7, 6))
    ax.plot(recall, precision, color="#16a34a", lw=2,
            label=f"PR curve (AP = {ap:.3f})")
    ax.axhline(y=baseline, color="#9ca3af", lw=1.5, linestyle="--",
               label=f"Baseline (prevalence = {baseline:.2f})")
    ax.set_xlabel("Recall")
    ax.set_ylabel("Precision")
    ax.set_title("Precision-Recall Curve — Churn Prediction Model", fontsize=13, pad=10)
    ax.legend(loc="upper right", frameon=False)
    ax.set_xlim([-0.01, 1.01])
    ax.set_ylim([-0.01, 1.05])
    fig.tight_layout()
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"PR curve saved:         {path}  (AP={ap:.4f})")


def save_confusion_matrix(y_test, y_pred, path: str):
    """Plot and save the confusion matrix with Active/Churned class labels."""
    cm = confusion_matrix(y_test, y_pred)

    _apply_style()
    fig, ax = plt.subplots(figsize=(6, 5))
    disp = ConfusionMatrixDisplay(
        confusion_matrix=cm,
        display_labels=["Active (0)", "Churned (1)"],
    )
    disp.plot(
        ax=ax,
        colorbar=False,
        cmap="Blues",
        values_format="d",
    )
    ax.set_title("Confusion Matrix — Churn Prediction Model", fontsize=13, pad=10)
    fig.tight_layout()
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Confusion matrix saved: {path}")


def save_shap_importance(model, X_train, feature_names: list, path: str, top_n: int = 10):
    """Compute SHAP values and save a horizontal bar chart of the top_n features by mean |SHAP|."""
    explainer   = shap.TreeExplainer(model)
    shap_values = explainer.shap_values(X_train)

    # Compute mean |SHAP| per feature, select top_n
    mean_abs_shap = np.abs(shap_values).mean(axis=0)
    top_idx       = np.argsort(mean_abs_shap)[-top_n:][::-1]
    top_features  = [feature_names[i] for i in top_idx]
    top_vals      = mean_abs_shap[top_idx]

    _apply_style()
    fig, ax = plt.subplots(figsize=(9, 6))
    bars = ax.barh(
        range(top_n), top_vals[::-1],
        color="#2563eb", alpha=0.85,
    )
    ax.set_yticks(range(top_n))
    ax.set_yticklabels(top_features[::-1], fontsize=10)
    ax.set_xlabel("Mean |SHAP value|  (impact on model output)")
    ax.set_title(
        f"Feature Importance (Top {top_n}) — SHAP Values",
        fontsize=13, pad=10,
    )

    # Annotate bar values
    for bar, val in zip(bars, top_vals[::-1]):
        ax.text(
            val + 0.001, bar.get_y() + bar.get_height() / 2,
            f"{val:.4f}", va="center", ha="left", fontsize=9, color="#374151",
        )

    fig.tight_layout()
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"SHAP importance saved:  {path}  (top {top_n} features)")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    """Train XGBoost churn model, evaluate on a stratified hold-out set, and save all artefacts."""
    os.makedirs(MODEL_DIR, exist_ok=True)

    con = open_warehouse()

    print("Loading features from mart_customer_churn_features...")
    df  = load_features(con)
    con.close()

    churn_rate = df[TARGET].mean()
    print(f"  Loaded {len(df)} rows, churn rate: {churn_rate:.2%}")

    X, feature_names = engineer_features(df)
    y = df[TARGET].values
    print(f"  Feature matrix: {X.shape[0]} rows × {X.shape[1]} features")

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )
    print(f"  Train: {len(X_train)}, Test: {len(X_test)}")

    # Scale pos_weight for class imbalance
    scale_pos = (y_train == 0).sum() / max((y_train == 1).sum(), 1)

    model = xgb.XGBClassifier(
        n_estimators=150,
        max_depth=3,
        learning_rate=0.05,
        subsample=0.70,
        colsample_bytree=0.70,
        min_child_weight=5,
        gamma=1.0,
        reg_alpha=1.0,
        reg_lambda=3.0,
        scale_pos_weight=scale_pos,
        eval_metric="auc",
        random_state=42,
        n_jobs=-1,
    )

    print("\nTraining XGBoost model...")
    model.fit(
        X_train, y_train,
        eval_set=[(X_test, y_test)],
        verbose=False,
    )

    y_pred = model.predict(X_test)
    y_prob = model.predict_proba(X_test)[:, 1]

    auc_score = roc_auc_score(y_test, y_prob)
    print("\nClassification Report:")
    print(classification_report(y_test, y_pred, target_names=["Active", "Churned"]))
    print(f"ROC-AUC (test set): {auc_score:.4f}")

    cv       = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    cv_aucs  = cross_val_score(model, X, y, cv=cv, scoring="roc_auc")
    print(f"5-fold CV ROC-AUC:  {cv_aucs.mean():.4f} ± {cv_aucs.std():.4f}")

    # Risk thresholds from full-dataset score distribution
    y_prob_all = model.predict_proba(X)[:, 1]
    thresholds = compute_risk_thresholds(y_prob_all)
    print(
        f"\nRisk thresholds: Low < {thresholds['low']:.3f} | "
        f"Medium [{thresholds['low']:.3f}, {thresholds['high']:.3f}) | "
        f"High >= {thresholds['high']:.3f}"
    )

    # --- Save model artifacts -------------------------------------------------
    joblib.dump(model, MODEL_PATH)
    with open(FEATURE_NAMES_PATH, "w") as f:
        json.dump(feature_names, f, indent=2)
    with open(THRESHOLDS_PATH, "w") as f:
        json.dump(thresholds, f, indent=2)

    print(f"\nModel saved:     {MODEL_PATH}")
    print(f"Features saved:  {FEATURE_NAMES_PATH}  ({len(feature_names)} features)")
    print(f"Thresholds saved:{THRESHOLDS_PATH}")

    # --- Generate plots -------------------------------------------------------
    print("\nGenerating evaluation plots...")
    save_roc_curve(y_test, y_prob, ROC_PLOT_PATH)
    save_pr_curve(y_test, y_prob, PR_PLOT_PATH)
    save_confusion_matrix(y_test, y_pred, CM_PLOT_PATH)
    save_shap_importance(model, X_train, feature_names, SHAP_PLOT_PATH, top_n=10)

    print("\nAll artefacts written to ml/models/")


if __name__ == "__main__":
    main()
