with source as (
    select * from {{ source('raw', 'billing_transactions') }}
),
renamed as (
    select
        transaction_id,
        customer_id,
        amount,
        currency,
        status,
        plan_type,
        billing_period_start,
        billing_period_end,
        created_at,
        loaded_at,
        source_system
    from source
)
select * from renamed
