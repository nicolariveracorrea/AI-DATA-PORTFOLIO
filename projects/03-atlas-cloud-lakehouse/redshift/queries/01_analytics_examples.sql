-- Consultas de consumo de ejemplo (BI / validación manual).

\set ON_ERROR_STOP on

-- Top categorías por ingresos en los últimos 30 días del batch.
SELECT
    category,
    currency,
    SUM(gross_revenue) AS gross_revenue,
    SUM(order_count) AS order_count,
    SUM(units_sold) AS units
FROM atlas_analytics.daily_sales
WHERE order_date >= (SELECT MAX(order_date) FROM atlas_analytics.daily_sales) - 30
GROUP BY category, currency
ORDER BY gross_revenue DESC, category
LIMIT 20;

-- Serie diaria con ticket medio ponderado.
SELECT
    order_date,
    SUM(gross_revenue) AS gross_revenue,
    SUM(order_count) AS orders,
    ROUND(SUM(gross_revenue) / NULLIF(SUM(order_count), 0), 2) AS avg_order_value
FROM atlas_analytics.daily_sales
GROUP BY order_date
ORDER BY order_date;

-- Motivos de cuarentena más frecuentes.
SELECT
    _errors,
    COUNT(*) AS row_count,
    MIN(_source_file) AS example_file
FROM atlas_staging.quarantine_orders
GROUP BY _errors
ORDER BY row_count DESC;

-- Último estado de calidad y reconciliación.
SELECT
    check_name,
    status,
    observed_value,
    expected_value,
    checked_at
FROM atlas_quality.check_results
WHERE checked_at >= DATEADD(day, -1, GETDATE())
ORDER BY checked_at DESC, check_name;

SELECT
    run_id,
    SUM(CASE WHEN status = 'FAIL' THEN 1 ELSE 0 END) AS failed_rows
FROM atlas_quality.reconciliation_results
GROUP BY run_id
ORDER BY MAX(checked_at) DESC
LIMIT 5;
