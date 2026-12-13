{% if target.type == 'bigquery' %}
{{ config(
    partition_by={"field": "order_date", "data_type": "date", "granularity": "day"},
    cluster_by=["customer_key", "product_key"]
) }}
{% endif %}

with lines as (

    select * from {{ ref('int_order_lines_enriched') }}
    where is_completed

),

customers as (

    select customer_key, customer_id from {{ ref('dim_customers') }}

),

products as (

    select product_key, product_id from {{ ref('dim_products') }}

),

final as (

    select
        l.order_line_id,
        l.order_id,
        l.order_date,
        l.date_key,
        l.year,
        l.month,
        l.year_month,
        l.month_start_date,
        c.customer_key,
        l.customer_id,
        p.product_key,
        l.product_id,
        'completed' as order_status,
        l.channel,
        l.country,
        l.segment,
        l.category,
        l.subcategory,
        l.quantity,
        l.unit_price,
        l.discount_pct,
        l.tax_pct,
        l.gross_amount,
        l.discount_amount,
        l.net_amount,
        l.tax_amount,
        l.cost_amount,
        l.gross_margin,
        l.margin_pct
    from lines as l
    left join customers as c
        on l.customer_id = c.customer_id
    left join products as p
        on l.product_id = p.product_id

)

select * from final
