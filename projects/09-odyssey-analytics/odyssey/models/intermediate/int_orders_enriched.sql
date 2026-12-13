with orders as (

    select * from {{ ref('stg_orders') }}

),

customers as (

    select * from {{ ref('stg_customers') }}

),

dates as (

    select * from {{ ref('stg_dates') }}

),

enriched as (

    select
        o.order_id,
        o.customer_id,
        c.full_name as customer_name,
        c.country,
        c.segment,
        o.order_date,
        d.date_key,
        d.year,
        d.quarter,
        d.month,
        d.month_name,
        d.year_month,
        d.month_start_date,
        d.day_of_week,
        d.day_name,
        d.is_weekend,
        o.order_status,
        o.channel,
        o.shipping_cost,
        o.currency,
        case when o.order_status = 'completed' then true else false end as is_completed,
        case when o.order_status in ('cancelled', 'refunded') then true else false end as is_lost
    from orders as o
    left join customers as c
        on o.customer_id = c.customer_id
    left join dates as d
        on o.order_date = d.date_day

)

select * from enriched
