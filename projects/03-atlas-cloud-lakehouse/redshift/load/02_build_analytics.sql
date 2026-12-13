-- Construye las tablas servidas a BI a partir de staging.
-- Full refresh idempotente: el pipeline Glue reescribe las capas S3 y este
-- script reemplaza el contenido de analytics para el mismo batch.

\set ON_ERROR_STOP on
\timing on

TRUNCATE atlas_analytics.fact_orders;

INSERT INTO atlas_analytics.fact_orders (
    order_id,
    customer_id,
    order_ts,
    order_date,
    status,
    product_id,
    category,
    quantity,
    unit_price,
    gross_revenue,
    currency,
    channel,
    _source_file,
    loaded_at
)
SELECT
    order_id,
    customer_id,
    order_ts,
    order_ts::DATE AS order_date,
    status,
    product_id,
    category,
    quantity,
    unit_price,
    ROUND(quantity * unit_price, 2) AS gross_revenue,
    currency,
    channel,
    _source_file,
    GETDATE() AS loaded_at
FROM atlas_staging.orders
WHERE status IN ('paid', 'shipped', 'delivered');

TRUNCATE atlas_analytics.daily_sales;

INSERT INTO atlas_analytics.daily_sales (
    order_date,
    category,
    currency,
    order_count,
    units_sold,
    gross_revenue,
    avg_order_value,
    refreshed_at
)
SELECT
    order_date,
    category,
    currency,
    COUNT(DISTINCT order_id) AS order_count,
    SUM(quantity) AS units_sold,
    SUM(gross_revenue) AS gross_revenue,
    ROUND(SUM(gross_revenue) / NULLIF(COUNT(DISTINCT order_id), 0), 2) AS avg_order_value,
    GETDATE() AS refreshed_at
FROM atlas_analytics.fact_orders
GROUP BY order_date, category, currency;

ANALYZE atlas_analytics.fact_orders;
ANALYZE atlas_analytics.daily_sales;

SELECT
    (SELECT COUNT(*) FROM atlas_analytics.fact_orders) AS fact_orders,
    (SELECT COUNT(*) FROM atlas_analytics.daily_sales) AS daily_sales;
