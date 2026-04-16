with billing as (
    select * from {{ ref('stg_billing_transactions') }}
),
customers as (
    select customer_id, customer_sk from {{ ref('dim_customer') }}
),
final as (
    select
        b.transaction_id,
        b.customer_id,
        c.customer_sk,
        b.amount,
        b.currency,
        b.status,
        b.plan_type,
        b.billing_period_start,
        b.billing_period_end,
        b.created_at as transaction_at,
        b.loaded_at,
        b.source_system
    from billing b
    left join customers c on b.customer_id = c.customer_id
)
select * from final
