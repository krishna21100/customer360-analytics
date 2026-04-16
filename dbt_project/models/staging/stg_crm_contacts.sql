with source as (
    select * from {{ source('raw', 'crm_contacts') }}
),
renamed as (
    select
        contact_id,
        customer_email,
        hubspot_id,
        lead_source,
        account_manager,
        lifecycle_stage,
        created_at,
        loaded_at,
        source_system
    from source
)
select * from renamed
