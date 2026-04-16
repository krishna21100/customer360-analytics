with source as (
    select * from {{ source('raw', 'app_events') }}
),
renamed as (
    select
        event_id,
        customer_id,
        event_type,
        event_timestamp,
        session_id,
        properties,
        loaded_at,
        source_system
    from source
)
select * from renamed
