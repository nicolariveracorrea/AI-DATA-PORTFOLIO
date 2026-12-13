-- Checks de calidad ejecutables en Redshift.
-- Cada ejecución es idempotente por run_id. Los checks de corrección fallan
-- con FAIL; la ratio de cuarentena es WARN > 10 % y FAIL > 25 %.
--
-- Uso:
--   psql ... -v run_id="2026-12-12T03:00Z" \
--     -f redshift/quality/01_quality_checks.sql

\set ON_ERROR_STOP on
\timing on

\if :{?run_id}
\else
    \set run_id adhoc
\endif

DELETE FROM atlas_quality.check_results WHERE run_id = :'run_id';

INSERT INTO atlas_quality.check_results (
    run_id, check_name, layer, status, observed_value, expected_value, details
)
SELECT
    :'run_id',
    'staging_has_rows',
    'staging',
    CASE WHEN COUNT(*) > 0 THEN 'PASS' ELSE 'FAIL' END,
    COUNT(*)::DOUBLE PRECISION,
    '> 0',
    'Una carga vacía es un fallo operativo, no un batch válido.'
FROM atlas_staging.orders;

INSERT INTO atlas_quality.check_results (
    run_id, check_name, layer, status, observed_value, expected_value, details
)
SELECT
    :'run_id',
    'staging_duplicate_order_ids',
    'staging',
    CASE WHEN COUNT(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
    COUNT(*)::DOUBLE PRECISION,
    '0',
    'order_id debe ser único después del dedupe de silver.'
FROM (
    SELECT order_id
    FROM atlas_staging.orders
    GROUP BY order_id
    HAVING COUNT(*) > 1
) duplicates;

INSERT INTO atlas_quality.check_results (
    run_id, check_name, layer, status, observed_value, expected_value, details
)
SELECT
    :'run_id',
    'fact_duplicate_order_ids',
    'analytics',
    CASE WHEN COUNT(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
    COUNT(*)::DOUBLE PRECISION,
    '0',
    'fact_orders se construye desde staging y debe conservar la unicidad.'
FROM (
    SELECT order_id
    FROM atlas_analytics.fact_orders
    GROUP BY order_id
    HAVING COUNT(*) > 1
) duplicates;

INSERT INTO atlas_quality.check_results (
    run_id, check_name, layer, status, observed_value, expected_value, details
)
SELECT
    :'run_id',
    'staging_row_count_matches_fact',
    'analytics',
    CASE WHEN ABS(staging_rows - fact_rows) = 0 THEN 'PASS' ELSE 'FAIL' END,
    ABS(staging_rows - fact_rows)::DOUBLE PRECISION,
    '0',
    'fact_orders debe tener una fila por pedido facturable de staging.'
FROM (
    SELECT
        (SELECT COUNT(*) FROM atlas_staging.orders WHERE status IN ('paid', 'shipped', 'delivered')) AS staging_rows,
        (SELECT COUNT(*) FROM atlas_analytics.fact_orders) AS fact_rows
) counts;

INSERT INTO atlas_quality.check_results (
    run_id, check_name, layer, status, observed_value, expected_value, details
)
SELECT
    :'run_id',
    'staging_invalid_quantity',
    'staging',
    CASE WHEN COUNT(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
    COUNT(*)::DOUBLE PRECISION,
    '0',
    'Cantidad debe estar entre 1 y 1000.'
FROM atlas_staging.orders
WHERE quantity IS NULL OR quantity <= 0 OR quantity > 1000;

INSERT INTO atlas_quality.check_results (
    run_id, check_name, layer, status, observed_value, expected_value, details
)
SELECT
    :'run_id',
    'staging_invalid_unit_price',
    'staging',
    CASE WHEN COUNT(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
    COUNT(*)::DOUBLE PRECISION,
    '0',
    'Precio unitario debe ser > 0 y <= 100000.00.'
FROM atlas_staging.orders
WHERE unit_price IS NULL OR unit_price <= 0 OR unit_price > 100000.00;

INSERT INTO atlas_quality.check_results (
    run_id, check_name, layer, status, observed_value, expected_value, details
)
SELECT
    :'run_id',
    'fact_revenue_matches_staging',
    'analytics',
    CASE WHEN ABS(f.revenue - s.revenue) <= 0.01 THEN 'PASS' ELSE 'FAIL' END,
    ABS(f.revenue - s.revenue)::DOUBLE PRECISION,
    '0.00',
    'fact=' || f.revenue::VARCHAR || '; staging=' || s.revenue::VARCHAR
FROM (
    SELECT COALESCE(SUM(gross_revenue), 0)::NUMERIC(18, 2) AS revenue
    FROM atlas_analytics.fact_orders
) f
CROSS JOIN (
    SELECT COALESCE(SUM(quantity * unit_price), 0)::NUMERIC(18, 2) AS revenue
    FROM atlas_staging.orders
    WHERE status IN ('paid', 'shipped', 'delivered')
) s;

INSERT INTO atlas_quality.check_results (
    run_id, check_name, layer, status, observed_value, expected_value, details
)
SELECT
    :'run_id',
    'daily_sales_revenue_matches_fact',
    'analytics',
    CASE WHEN ABS(d.revenue - f.revenue) <= 0.01 THEN 'PASS' ELSE 'FAIL' END,
    ABS(d.revenue - f.revenue)::DOUBLE PRECISION,
    '0.00',
    'daily=' || d.revenue::VARCHAR || '; fact=' || f.revenue::VARCHAR
FROM (
    SELECT COALESCE(SUM(gross_revenue), 0)::NUMERIC(18, 2) AS revenue
    FROM atlas_analytics.daily_sales
) d
CROSS JOIN (
    SELECT COALESCE(SUM(gross_revenue), 0)::NUMERIC(18, 2) AS revenue
    FROM atlas_analytics.fact_orders
) f;

INSERT INTO atlas_quality.check_results (
    run_id, check_name, layer, status, observed_value, expected_value, details
)
SELECT
    :'run_id',
    'daily_sales_units_match_fact',
    'analytics',
    CASE WHEN ABS(d.units - f.units) = 0 THEN 'PASS' ELSE 'FAIL' END,
    ABS(d.units - f.units)::DOUBLE PRECISION,
    '0',
    'Las unidades agregadas no deben perderse al agrupar.'
FROM (
    SELECT COALESCE(SUM(units_sold), 0)::BIGINT AS units
    FROM atlas_analytics.daily_sales
) d
CROSS JOIN (
    SELECT COALESCE(SUM(quantity), 0)::BIGINT AS units
    FROM atlas_analytics.fact_orders
) f;

INSERT INTO atlas_quality.check_results (
    run_id, check_name, layer, status, observed_value, expected_value, details
)
SELECT
    :'run_id',
    'staging_future_orders',
    'staging',
    CASE WHEN COUNT(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
    COUNT(*)::DOUBLE PRECISION,
    '0',
    'Un pedido con order_ts futura indica reloj o dato corrupto.'
FROM atlas_staging.orders
WHERE order_ts > GETDATE();

INSERT INTO atlas_quality.check_results (
    run_id, check_name, layer, status, observed_value, expected_value, details
)
SELECT
    :'run_id',
    'staging_currency_supported',
    'staging',
    CASE WHEN COUNT(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
    COUNT(*)::DOUBLE PRECISION,
    '0',
    'Solo USD y EUR están soportados por el contrato actual.'
FROM atlas_staging.orders
WHERE currency NOT IN ('USD', 'EUR');

INSERT INTO atlas_quality.check_results (
    run_id, check_name, layer, status, observed_value, expected_value, details
)
SELECT
    :'run_id',
    'quarantine_has_reasons',
    'staging',
    CASE WHEN COUNT(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
    COUNT(*)::DOUBLE PRECISION,
    '0',
    'Cada fila de cuarentena debe tener un motivo legible.'
FROM atlas_staging.quarantine_orders
WHERE _errors IS NULL OR TRIM(_errors) = '';

INSERT INTO atlas_quality.check_results (
    run_id, check_name, layer, status, observed_value, expected_value, details
)
SELECT
    :'run_id',
    'quarantine_ratio',
    'staging',
    CASE
        WHEN q.ratio > 0.25 THEN 'FAIL'
        WHEN q.ratio > 0.10 THEN 'WARN'
        ELSE 'PASS'
    END,
    q.ratio,
    '<= 0.25 (WARN > 0.10)',
    'quarantine=' || q.quarantine_rows::VARCHAR || '; staging=' || q.staging_rows::VARCHAR
FROM (
    SELECT
        s.n AS staging_rows,
        qq.n AS quarantine_rows,
        CASE
            WHEN (s.n + qq.n) = 0 THEN 0::DOUBLE PRECISION
            ELSE qq.n::DOUBLE PRECISION / (s.n + qq.n)
        END AS ratio
    FROM (SELECT COUNT(*) AS n FROM atlas_staging.orders) s
    CROSS JOIN (SELECT COUNT(*) AS n FROM atlas_staging.quarantine_orders) qq
) q;

INSERT INTO atlas_quality.check_results (
    run_id, check_name, layer, status, observed_value, expected_value, details
)
SELECT
    :'run_id',
    'gold_negative_metrics',
    'analytics',
    CASE WHEN COUNT(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
    COUNT(*)::DOUBLE PRECISION,
    '0',
    'Unidades o ingresos negativos indican un error de agregación.'
FROM atlas_analytics.daily_sales
WHERE units_sold < 0 OR gross_revenue < 0;

SELECT
    check_name,
    layer,
    status,
    observed_value,
    expected_value,
    details
FROM atlas_quality.check_results
WHERE run_id = :'run_id'
ORDER BY
    CASE status WHEN 'FAIL' THEN 0 WHEN 'WARN' THEN 1 ELSE 2 END,
    check_name;
