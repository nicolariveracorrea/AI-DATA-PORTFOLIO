{% if target.type == 'bigquery' %}
{{ config(
    partition_by={"field": "month_start_date", "data_type": "date", "granularity": "month"},
    cluster_by=["channel"]
) }}
{% endif %}

with order_lines as (

    select
        order_id,
        customer_id,
        year,
        month,
        year_month,
        month_start_date,
        channel,
        sum(quantity) as units,
        sum(gross_amount) as gross_revenue,
        sum(discount_amount) as discount_amount,
        sum(net_amount) as net_revenue,
        sum(tax_amount) as tax_amount
    from {{ ref('fct_ventas') }}
    group by
        order_id,
        customer_id,
        year,
        month,
        year_month,
        month_start_date,
        channel

),

shipping as (

    select
        order_id,
        shipping_cost
    from {{ ref('int_orders_enriched') }}
    where is_completed

),

order_level as (

    select
        l.*,
        coalesce(s.shipping_cost, 0) as shipping_revenue,
        l.net_revenue + l.tax_amount + coalesce(s.shipping_cost, 0) as total_revenue
    from order_lines as l
    left join shipping as s
        on l.order_id = s.order_id

),

monthly as (

    select
        year,
        month,
        year_month,
        month_start_date,
        channel,
        count(*) as orders,
        count(distinct customer_id) as customers,
        sum(units) as units,
        round(sum(gross_revenue), 2) as gross_revenue,
        round(sum(discount_amount), 2) as discount_amount,
        round(sum(net_revenue), 2) as net_revenue,
        round(sum(tax_amount), 2) as tax_amount,
        round(sum(shipping_revenue), 2) as shipping_revenue,
        round(sum(total_revenue), 2) as total_revenue
    from order_level
    group by
        year,
        month,
        year_month,
        month_start_date,
        channel

),

with_history as (

    select
        *,
        lag(net_revenue) over (
            partition by channel
            order by year_month
        ) as previous_net_revenue,
        sum(net_revenue) over (
            partition by channel
            order by year_month
            rows between unbounded preceding and current row
        ) as cumulative_net_revenue
    from monthly

)

select
    year_month || '-' || channel as ingresos_key,
    year,
    month,
    year_month,
    month_start_date,
    channel,
    orders,
    customers,
    units,
    gross_revenue,
    discount_amount,
    net_revenue,
    tax_amount,
    shipping_revenue,
    total_revenue,
    round(net_revenue / nullif(orders, 0), 2) as net_revenue_per_order,
    round(total_revenue / nullif(orders, 0), 2) as avg_order_value,
    round(net_revenue / nullif(customers, 0), 2) as net_revenue_per_customer,
    round(discount_amount / nullif(gross_revenue, 0), 4) as discount_rate,
    round(
        (net_revenue - previous_net_revenue) / nullif(previous_net_revenue, 0),
        4
    ) as revenue_mom_pct,
    cumulative_net_revenue
from with_history
