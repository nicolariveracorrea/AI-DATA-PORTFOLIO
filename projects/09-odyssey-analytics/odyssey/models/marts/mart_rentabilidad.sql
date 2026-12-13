{% if target.type == 'bigquery' %}
{{ config(
    partition_by={"field": "month_start_date", "data_type": "date", "granularity": "month"},
    cluster_by=["category"]
) }}
{% endif %}

with monthly as (

    select
        year,
        month,
        year_month,
        month_start_date,
        category,
        sum(quantity) as units,
        round(sum(net_amount), 2) as net_revenue,
        round(sum(cost_amount), 2) as cogs,
        round(sum(gross_margin), 2) as gross_margin
    from {{ ref('fct_ventas') }}
    group by
        year,
        month,
        year_month,
        month_start_date,
        category

),

with_totals as (

    select
        *,
        sum(net_revenue) over (
            partition by year_month
        ) as month_net_revenue,
        row_number() over (
            partition by year_month
            order by gross_margin desc
        ) as margin_rank
    from monthly

)

select
    year_month || '-' || category as rentabilidad_key,
    year,
    month,
    year_month,
    month_start_date,
    category,
    units,
    net_revenue,
    cogs,
    gross_margin,
    round(gross_margin / nullif(net_revenue, 0), 4) as margin_pct,
    round(net_revenue / nullif(month_net_revenue, 0), 4) as revenue_share,
    round(gross_margin / nullif(units, 0), 2) as gross_margin_per_unit,
    margin_rank
from with_totals
