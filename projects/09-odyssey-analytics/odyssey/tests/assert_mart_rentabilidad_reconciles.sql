-- mart_rentabilidad debe reconciliar margen y COGS con fct_ventas.
with fct as (

    select
        year_month,
        category,
        sum(net_amount) as net_revenue,
        sum(cost_amount) as cogs,
        sum(gross_margin) as gross_margin
    from {{ ref('fct_ventas') }}
    group by year_month, category

),

mart as (

    select
        year_month,
        category,
        net_revenue,
        cogs,
        gross_margin
    from {{ ref('mart_rentabilidad') }}

)

select
    coalesce(fct.year_month, mart.year_month) as year_month,
    coalesce(fct.category, mart.category) as category,
    fct.net_revenue as fct_net_revenue,
    mart.net_revenue as mart_net_revenue,
    fct.gross_margin as fct_gross_margin,
    mart.gross_margin as mart_gross_margin
from fct
full outer join mart
    on fct.year_month = mart.year_month
   and fct.category = mart.category
where abs(coalesce(fct.net_revenue, 0) - coalesce(mart.net_revenue, 0)) > 0.01
   or abs(coalesce(fct.gross_margin, 0) - coalesce(mart.gross_margin, 0)) > 0.01
   or abs(coalesce(fct.cogs, 0) - coalesce(mart.cogs, 0)) > 0.01
