with summary as (
    select
        customer_id,
        count(transaction_id) as total_transactions,
        sum(case when status = 'success' then amount else 0 end) as total_revenue,
        avg(case when status = 'success' then amount end) as avg_transaction_amount,
        min(created_at) as first_payment_at,
        max(created_at) as last_payment_at,
        count(case when status = 'failed' then 1 end) as failed_payments,
        round(
            count(case when status = 'failed' then 1 end)::double /
            nullif(count(transaction_id), 0), 4
        ) as failed_payment_rate,
        current_timestamp as loaded_at,
        'billing_aggregate' as source_system
    from {{ ref('stg_billing_transactions') }}
    group by customer_id
)
select * from summary
