with customers as (
    select * from {{ ref('stg_customers') }}
),
crm as (
    select * from {{ ref('stg_crm_contacts') }}
),
enriched as (
    select
        c.customer_id,
        c.email,
        c.phone,
        c.first_name,
        c.last_name,
        c.plan_type,
        c.region,
        c.city,
        c.is_active,
        c.churned_at,
        c.created_at,
        c.updated_at,
        crm.hubspot_id,
        crm.lead_source,
        crm.account_manager,
        crm.lifecycle_stage,
        current_timestamp as loaded_at,
        'intermediate' as source_system
    from customers c
    left join crm on c.email = crm.customer_email
)
select * from enriched
