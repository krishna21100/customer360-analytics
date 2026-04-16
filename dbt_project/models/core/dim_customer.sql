-- SCD Type 2: each row represents a version of a customer record
-- In a full SCD2 implementation, we'd compare current vs incoming records
-- For this batch pipeline, we build the current state with versioning support
with enriched as (
    select * from {{ ref('int_customer_enriched') }}
),
billing as (
    select * from {{ ref('int_customer_billing_summary') }}
),
activity as (
    select * from {{ ref('int_customer_activity_summary') }}
),
final as (
    select
        -- Surrogate key (in full SCD2 this would be a hash of customer_id + valid_from)
        e.customer_id || '_' || strftime(current_timestamp, '%Y%m%d') as customer_sk,
        e.customer_id,
        e.email,
        e.phone,
        e.first_name,
        e.last_name,
        e.plan_type,
        e.region,
        e.city,
        e.is_active,
        e.churned_at,
        e.hubspot_id,
        e.lead_source,
        e.account_manager,
        e.lifecycle_stage,
        -- Billing metrics
        coalesce(b.total_transactions, 0) as total_transactions,
        coalesce(b.total_revenue, 0) as lifetime_value,
        coalesce(b.avg_transaction_amount, 0) as avg_transaction_amount,
        b.first_payment_at,
        b.last_payment_at,
        coalesce(b.failed_payments, 0) as failed_payments,
        coalesce(b.failed_payment_rate, 0) as failed_payment_rate,
        -- Activity metrics
        coalesce(a.total_events, 0) as total_events,
        coalesce(a.total_sessions, 0) as total_sessions,
        coalesce(a.login_count, 0) as login_count,
        coalesce(a.login_count_last_30d, 0) as login_count_last_30d,
        coalesce(a.feature_use_count, 0) as feature_use_count,
        coalesce(a.feature_use_last_30d, 0) as feature_use_last_30d,
        coalesce(a.days_since_last_activity, 999) as days_since_last_activity,
        a.last_seen_at,
        -- SCD2 columns
        e.created_at as valid_from,
        cast('9999-12-31' as timestamp) as valid_to,
        true as is_current,
        -- Audit
        current_timestamp as loaded_at,
        'customer360_core' as source_system
    from enriched e
    left join billing b on e.customer_id = b.customer_id
    left join activity a on e.customer_id = a.customer_id
)
select * from final
