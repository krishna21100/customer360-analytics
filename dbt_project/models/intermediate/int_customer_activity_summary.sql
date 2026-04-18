with events as (
    select * from {{ ref('stg_app_events') }}
),
summary as (
    select
        customer_id,
        count(event_id) as total_events,
        count(distinct session_id) as total_sessions,
        count(case when event_type = 'login' then 1 end) as login_count,
        count(case when event_type = 'feature_use' then 1 end) as feature_use_count,
        count(case when event_type = 'export' then 1 end) as export_count,
        count(case when event_type = 'login'
            and event_timestamp::timestamp >= (current_timestamp - interval '30 days')::timestamp then 1 end) as login_count_last_30d,
        count(case when event_type = 'feature_use'
            and event_timestamp::timestamp >= (current_timestamp - interval '30 days')::timestamp then 1 end) as feature_use_last_30d,
        min(event_timestamp) as first_seen_at,
        max(event_timestamp) as last_seen_at,
        date_diff('day', max(event_timestamp)::timestamp, current_date::timestamp) as days_since_last_activity,
        current_timestamp as loaded_at,
        'events_aggregate' as source_system
    from events
    group by customer_id
)
select * from summary
