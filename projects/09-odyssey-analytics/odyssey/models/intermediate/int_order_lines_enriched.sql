with lines as (

    select * from {{ ref('stg_order_lines') }}

),

orders as (

    select * from {{ ref('int_orders_enriched') }}

),

products as (

    select * from {{ ref('stg_products') }}

),

joined as (

    select
        l.order_line_id,
        l.order_id,
        l.product_id,
        o.customer_id,
        o.customer_name,
        o.country,
        o.segment,
        o.order_date,
        o.date_key,
        o.year,
        o.quarter,
        o.month,
        o.month_name,
        o.year_month,
        o.month_start_date,
        o.channel,
        o.order_status,
        o.is_completed,
        p.product_name,
        p.category,
        p.subcategory,
        p.unit_cost as product_unit_cost,
        l.quantity,
        l.unit_price,
        l.discount_pct,
        l.tax_pct,
        round(l.quantity * l.unit_price, 2) as gross_amount,
        round(l.quantity * l.unit_price * l.discount_pct, 2) as discount_amount
    from lines as l
    left join orders as o
        on l.order_id = o.order_id
    left join products as p
        on l.product_id = p.product_id

),

calculated as (

    select
        *,
        gross_amount - discount_amount as net_amount,
        round(quantity * product_unit_cost, 2) as cost_amount
    from joined

)

select
    order_line_id,
    order_id,
    product_id,
    customer_id,
    customer_name,
    country,
    segment,
    order_date,
    date_key,
    year,
    quarter,
    month,
    month_name,
    year_month,
    month_start_date,
    channel,
    order_status,
    is_completed,
    product_name,
    category,
    subcategory,
    quantity,
    unit_price,
    discount_pct,
    tax_pct,
    gross_amount,
    discount_amount,
    net_amount,
    round(net_amount * tax_pct, 2) as tax_amount,
    cost_amount,
    net_amount - cost_amount as gross_margin,
    round(
        (net_amount - cost_amount) / nullif(net_amount, 0),
        4
    ) as margin_pct
from calculated
