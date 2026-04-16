with events as (
    select * from {{ ref('stg_app_events') }}
),
customers as (
    select customer_id, customer_sk from {{ ref('dim_customer') }}
),
final as (
    select
        e.event_id,
        e.customer_id,
        c.customer_sk,
        e.event_type,
        e.event_timestamp,
        e.session_id,
        e.properties,
        e.loaded_at,
        e.source_system
    from events e
    left join customers c on e.customer_id = c.customer_id
)
select * from final
