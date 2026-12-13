-- Reconciliación gold: tabla interna daily_sales vs Spectrum External Table.
--
-- Prerrequisitos:
--   1. El crawler gold catalogó daily_sales.
--   2. redshift/spectrum/01_external_schema.sql creó atlas_spectrum.
--   3. quality/01_quality_checks.sql validó staging y analytics.
--
-- La comparación se hace por fecha/categoría/moneda con tolerancia de 0.01.
-- Una fila ausente en cualquiera de los dos lados es FAIL, no se oculta con
-- coalesce a cero. Así se detectan particiones no crawleadas o no cargadas.
--
-- Uso:
--   psql ... -v run_id="2026-12-12T03:00Z" \
--     -f redshift/reconciliation/01_reconcile_lake_vs_warehouse.sql

\set ON_ERROR_STOP on
\timing on

\if :{?run_id}
\else
    \set run_id adhoc
\endif

DELETE FROM atlas_quality.reconciliation_results WHERE run_id = :'run_id';

INSERT INTO atlas_quality.reconciliation_results (
    run_id,
    order_date,
    category,
    currency,
    warehouse_revenue,
    lake_revenue,
    revenue_diff,
    tolerance,
    status
)
SELECT
    :'run_id',
    COALESCE(w.order_date_key, l.order_date_key)::DATE AS order_date,
    COALESCE(w.category, l.category) AS category,
    COALESCE(w.currency, l.currency) AS currency,
    COALESCE(w.warehouse_revenue, 0)::NUMERIC(16, 2) AS warehouse_revenue,
    COALESCE(l.lake_revenue, 0)::NUMERIC(16, 2) AS lake_revenue,
    (COALESCE(w.warehouse_revenue, 0) - COALESCE(l.lake_revenue, 0))::NUMERIC(16, 2) AS revenue_diff,
    0.01::NUMERIC(16, 2) AS tolerance,
    CASE
        WHEN w.order_date_key IS NULL OR l.order_date_key IS NULL THEN 'FAIL'
        WHEN ABS(COALESCE(w.warehouse_revenue, 0) - COALESCE(l.lake_revenue, 0)) <= 0.01 THEN 'PASS'
        ELSE 'FAIL'
    END AS status
FROM (
    SELECT
        order_date::VARCHAR(10) AS order_date_key,
        category,
        currency,
        SUM(gross_revenue)::NUMERIC(16, 2) AS warehouse_revenue
    FROM atlas_analytics.daily_sales
    GROUP BY 1, 2, 3
) w
FULL OUTER JOIN (
    SELECT
        order_date::VARCHAR(10) AS order_date_key,
        category,
        currency,
        (SUM(gross_revenue_cents) / 100.0)::NUMERIC(16, 2) AS lake_revenue
    FROM atlas_spectrum.daily_sales
    GROUP BY 1, 2, 3
) l
    ON w.order_date_key = l.order_date_key
   AND w.category = l.category
   AND w.currency = l.currency;

SELECT
    order_date,
    category,
    currency,
    warehouse_revenue,
    lake_revenue,
    revenue_diff,
    status
FROM atlas_quality.reconciliation_results
WHERE run_id = :'run_id'
ORDER BY
    CASE status WHEN 'FAIL' THEN 0 WHEN 'WARN' THEN 1 ELSE 2 END,
    order_date,
    category,
    currency;

SELECT
    COUNT(*) AS rows_compared,
    SUM(CASE WHEN status = 'FAIL' THEN 1 ELSE 0 END) AS rows_failed,
    SUM(CASE WHEN status = 'PASS' THEN 1 ELSE 0 END) AS rows_passed
FROM atlas_quality.reconciliation_results
WHERE run_id = :'run_id';
