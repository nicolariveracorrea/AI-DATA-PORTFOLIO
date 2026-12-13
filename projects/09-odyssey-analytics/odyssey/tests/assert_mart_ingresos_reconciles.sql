-- mart_ingresos debe reconciliar con fct_ventas (producto) y con los pedidos
-- completados de int_orders_enriched (conteo). Tolerancia: 1 céntimo.
with fct as (

    select
        year_month,
        channel,
        count(distinct order_id) as orders,
        sum(net_amount) as net_revenue
    from {{ ref('fct_ventas') }}
    group by year_month, channel

),

mart as (

    select
        year_month,
        channel,
        orders,
        net_revenue
    from {{ ref('mart_ingresos') }}

)

select
    coalesce(fct.year_month, mart.year_month) as year_month,
    coalesce(fct.channel, mart.channel) as channel,
    fct.orders as fct_orders,
    mart.orders as mart_orders,
    fct.net_revenue as fct_net_revenue,
    mart.net_revenue as mart_net_revenue
from fct
full outer join mart
    on fct.year_month = mart.year_month
   and fct.channel = mart.channel
where abs(coalesce(fct.net_revenue, 0) - coalesce(mart.net_revenue, 0)) > 0.01
   or coalesce(fct.orders, 0) <> coalesce(mart.orders, 0)
