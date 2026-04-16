-- Wide denormalised Customer 360 table — one row per current customer.
-- Joins dim_customer (identity + billing + activity) with churn scores.
-- The single table needed by most BI dashboards and operational reports.
-- Filters is_current = true so only the latest SCD2 snapshot is included.
--
-- Note: total_support_tickets is stubbed as 0 — a support ticket source
-- (e.g. Zendesk) has not yet been integrated into this pipeline.

with customers as (
    select * from {{ ref('dim_customer') }}
    where is_current = true
),

-- Read from the ML-pipeline-written scores table (marts.churn_scores),
-- not the dbt placeholder mart_churn_scores which has null scores.
scores as (
    select
        customer_id,
        churn_probability,
        risk_bucket
    from marts.churn_scores
),

features as (
    select
        customer_id,
        account_age_days
    from {{ ref('mart_customer_churn_features') }}
),

final as (
    select
        -- Identity
        c.customer_id,
        c.first_name || ' ' || c.last_name                         as full_name,
        c.email,
        c.phone,
        c.plan_type,
        c.region,

        -- Tenure
        cast(c.valid_from as date)                                  as signup_date,
        coalesce(f.account_age_days, 0)                             as account_age_days,

        -- Churn status
        case when c.is_active = false or c.churned_at is not null
             then true else false end                               as is_churned,

        -- Monetary (billing)
        coalesce(c.lifetime_value, 0)                               as lifetime_value,
        coalesce(c.total_transactions, 0)                           as total_transactions,
        coalesce(c.avg_transaction_amount, 0)                       as avg_transaction_amount,
        coalesce(c.failed_payments, 0)                              as failed_payments,
        coalesce(c.failed_payment_rate, 0)                          as failed_payment_rate,

        -- Activity / engagement
        coalesce(c.login_count_last_30d, 0)                         as login_count_last_30d,
        coalesce(c.feature_use_last_30d, 0)                         as feature_use_last_30d,
        coalesce(c.days_since_last_activity, 999)                   as days_since_last_activity,

        -- Support (stub — Zendesk integration pending)
        cast(0 as integer)                                          as total_support_tickets,

        -- Churn prediction scores
        coalesce(s.churn_probability, null)                         as churn_probability,
        coalesce(s.risk_bucket, 'Unknown')                          as risk_bucket,

        -- Audit
        current_timestamp                                           as loaded_at,
        'mart_customer_360'                                         as source_system

    from customers c
    left join scores   s on c.customer_id = s.customer_id
    left join features f on c.customer_id = f.customer_id
)

select * from final
