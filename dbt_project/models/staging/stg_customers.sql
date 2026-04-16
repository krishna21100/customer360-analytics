with source as (
    select * from {{ source('raw', 'customers') }}
),
renamed as (
    select
        customer_id,
        email,
        phone,
        first_name,
        last_name,
        plan_type,
        region,
        city,
        is_active,
        churned_at,
        created_at,
        updated_at,
        loaded_at,
        source_system
    from source
)
select * from renamed
