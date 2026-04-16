-- LTV and cohort analysis mart
with customers as (
    select * from {{ ref('dim_customer') }}
    where is_current = true
),
cohorts as (
    select
        customer_id,
        date_trunc('month', valid_from) as cohort_month,
        plan_type,
        region,
        lifetime_value,
        total_transactions,
        is_active,
        churned_at,
        loaded_at,
        source_system
    from customers
),
cohort_summary as (
    select
        cohort_month,
        plan_type,
        count(customer_id) as cohort_size,
        sum(lifetime_value) as total_ltv,
        avg(lifetime_value) as avg_ltv,
        count(case when is_active = false then 1 end) as churned_count,
        count(case when is_active = true then 1 end) as active_count,
        max(loaded_at) as loaded_at,
        max(source_system) as source_system
    from cohorts
    group by cohort_month, plan_type
)
select * from cohort_summary
