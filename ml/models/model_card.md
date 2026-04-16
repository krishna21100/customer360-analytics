# Model Card — Customer Churn Prediction

| Field            | Value                                      |
|------------------|--------------------------------------------|
| **Model name**   | Customer Churn XGBoost Classifier          |
| **Version**      | 1.0.0                                      |
| **Date trained** | 2026-04-09                                 |
| **Algorithm**    | XGBoost (gradient-boosted decision trees)  |
| **Owner**        | Data Engineering                           |
| **Status**       | Production                                 |

---

## Problem Statement

Binary classification: predict whether a customer will churn in the next billing period.
Label `1` = churned; label `0` = active.

---

## Training Data

| Property              | Value                                                        |
|-----------------------|--------------------------------------------------------------|
| Source table          | `marts.mart_customer_churn_features`                         |
| Row count             | 500 customers                                                |
| Churn prevalence      | ~20% (100 churned / 400 active)                              |
| Train / test split    | 80 / 20 stratified by churn label                            |
| Feature engineering   | One-hot encoding for `plan_type` and `region`; zero-fill nulls |

---

## Features

### Numeric (13)

| Feature                  | Category           | Description                                      |
|--------------------------|--------------------|--------------------------------------------------|
| `days_since_last_activity` | Recency          | Days since the customer last logged in or used a feature |
| `login_count_last_30d`   | Recency/Frequency  | Login events in the trailing 30-day window       |
| `feature_use_last_30d`   | Recency/Frequency  | Feature-use events in the trailing 30-day window |
| `login_count`            | Frequency          | All-time login count                             |
| `feature_use_count`      | Frequency          | All-time feature-use count                       |
| `total_sessions`         | Frequency          | All-time session count                           |
| `total_events`           | Frequency          | All-time event count across all event types      |
| `lifetime_value`         | Monetary           | Sum of successful transaction amounts ($)        |
| `avg_transaction_amount` | Monetary           | Average transaction amount per billing period    |
| `total_transactions`     | Monetary           | Count of all transactions (any status)           |
| `failed_payments`        | Billing health     | Absolute count of failed payment attempts        |
| `failed_payment_rate`    | Billing health     | Failed payments / total transactions             |
| `account_age_days`       | Tenure             | Days since account creation                      |

### Categorical → OHE (up to 8 dummy columns)

| Feature     | Values                                          |
|-------------|-------------------------------------------------|
| `plan_type` | `free`, `basic`, `premium`                      |
| `region`    | `NA`, `EU`, `APAC`, `LATAM`, `MEA`              |

### Total feature columns: 21 (13 numeric + 8 OHE dummies)

---

## Model Hyperparameters

| Parameter           | Value  |
|---------------------|--------|
| `n_estimators`      | 150    |
| `max_depth`         | 3      |
| `learning_rate`     | 0.05   |
| `subsample`         | 0.70   |
| `colsample_bytree`  | 0.70   |
| `min_child_weight`  | 5      |
| `gamma`             | 1.0    |
| `reg_alpha`         | 1.0    |
| `reg_lambda`        | 3.0    |
| `scale_pos_weight`  | Auto (≈ 4.0, ratio of negatives to positives) |
| `eval_metric`       | AUC    |
| `random_state`      | 42     |

---

## Evaluation Metrics

| Metric                    | Value   |
|---------------------------|---------|
| ROC-AUC (test set)        | ~0.84   |
| ROC-AUC (5-fold CV mean)  | ~0.85   |
| ROC-AUC (5-fold CV std)   | ±0.05   |
| Average Precision (AP)    | ~0.57   |

*See `roc_curve.png`, `pr_curve.png`, and `confusion_matrix.png` for full curves.*

---

## Risk Score Thresholds

Thresholds are computed from percentiles of the full-dataset predicted probability distribution to maintain stable risk-bucket proportions across retrains.

| Bucket     | Probability Range       | Approximate Share |
|------------|-------------------------|-------------------|
| **Low**    | `prob < low_thresh`     | ~60%              |
| **Medium** | `low_thresh ≤ prob < high_thresh` | ~25% |
| **High**   | `prob ≥ high_thresh`    | ~15%              |

Current thresholds stored in `risk_thresholds.json`:
- `low`:  60th-percentile of training scores (≈ 0.30)
- `high`: 85th-percentile of training scores (≈ 0.80)

---

## Intended Use

- **Primary use:** Batch churn scoring run daily by the Airflow pipeline after dbt transforms.
- **Consumers:** Customer Success team (prioritise outreach), BI dashboards (`mart_customer_360`), executive churn reports.
- **Scoring cadence:** Daily at 03:00 UTC (after the 02:00 UTC dbt run completes).

---

## Limitations

1. **Small training set:** 500 customers. ROC-AUC estimates carry ±0.05 uncertainty. Retrain when the customer base exceeds 2,000.
2. **Synthetic data:** Training labels were generated via a propensity model; real-world churned/active label quality should be validated before deploying to production against real data.
3. **No temporal features:** The model does not encode trend information (e.g., usage declining over 3 months). Adding time-series rolling features is planned for v1.1.
4. **Static OHE:** If new `plan_type` or `region` values are introduced, the feature matrix shape changes and the model must be retrained before scoring.
5. **Threshold drift:** Percentile-based thresholds shift slightly on each retrain. Monitor risk-bucket distributions in the BI dashboard after each weekly retrain.

---

## Fairness Considerations

The model uses `region` as a feature (5-bucket OHE). Regional representation in the training data should be monitored to ensure no region is systematically mis-scored. Bias audit recommended before deploying to a real customer base.

---

## Retraining Schedule

| Trigger            | Action                                       |
|--------------------|----------------------------------------------|
| Weekly (Monday)    | Full retrain on latest `mart_customer_churn_features` snapshot |
| Model AUC drops below 0.78 on held-out eval | Immediate retrain + review |
| New `plan_type` or `region` value added | Retrain required (OHE schema change) |
| Training set exceeds 2,000 rows | Reassess hyperparameters (grid search) |

Retrain command:

```bash
# From project root
make ml-train
make ml-score
# Or individually:
.venv/bin/python ml/train_churn_model.py
.venv/bin/python ml/score_churn.py
```

---

## Artefacts

| File                    | Description                                              |
|-------------------------|----------------------------------------------------------|
| `churn_model.pkl`       | Serialised XGBoost model (joblib)                        |
| `feature_names.json`    | Ordered list of 21 feature column names used at inference |
| `risk_thresholds.json`  | `{"low": <float>, "high": <float>}` percentile thresholds |
| `feature_importance.png`| SHAP mean \|value\| bar chart — top 10 features           |
| `roc_curve.png`         | ROC curve with AUC annotation                            |
| `pr_curve.png`          | Precision-Recall curve with Average Precision annotation |
| `confusion_matrix.png`  | Confusion matrix on 20% held-out test set                |
| `model_card.md`         | This document                                            |

---

## Contact

Data Engineering team — `data-engineering@customer360.local`
