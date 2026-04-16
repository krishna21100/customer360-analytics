-- This mart is populated by the ML pipeline (score_churn.py writes results here)
-- The model reads from a file written by the ML pipeline
-- We reference the churn features and add placeholder score columns
-- In production, ML scores would be loaded back into the warehouse
with features as (
    select * from {{ ref('mart_customer_churn_features') }}
)
select
    customer_id,
    customer_sk,
    plan_type,
    days_since_last_activity,
    failed_payments,
    login_count,
    lifetime_value,
    churn_label,
    -- Placeholder: actual scores filled by ML pipeline
    cast(null as double) as churn_probability,
    cast(null as varchar) as risk_bucket,
    loaded_at,
    source_system
from features
