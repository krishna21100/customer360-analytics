-- Feature table for churn prediction model.
-- Kept to ~17 meaningful features — recency, frequency, monetary, billing health, tenure.
-- 'region' replaces 'country' to avoid ~170-column one-hot expansion.
with customers as (
    select * from {{ ref('dim_customer') }}
    where is_current = true
),
final as (
    select
        customer_id,
        customer_sk,
        plan_type,
        region,
        -- Recency
        days_since_last_activity,
        login_count_last_30d,
        feature_use_last_30d,
        -- Frequency (all-time)
        login_count,
        feature_use_count,
        total_sessions,
        total_events,
        -- Monetary
        lifetime_value,
        avg_transaction_amount,
        total_transactions,
        -- Billing health
        failed_payments,
        failed_payment_rate,
        -- Tenure
        date_diff('day', valid_from::timestamp, current_timestamp::timestamp) as account_age_days,
        -- Target variable
        case when is_active = false or churned_at is not null then 1 else 0 end as churn_label,
        loaded_at,
        source_system
    from customers
)
select * from final
