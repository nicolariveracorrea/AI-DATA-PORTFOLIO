-- Scheduled query: snapshot idempotente del KPI diario por canal.
-- Programar con bigquery/create_scheduled_query.sh; NO ejecutado aquí.
-- Requiere odyssey_marts.kpi_diario (ver bigquery/ddl.sql) y fct_ventas.

MERGE `odyssey_marts.kpi_diario` AS target
USING (
    SELECT
        f.order_date AS report_date,
        f.channel,
        COUNT(DISTINCT f.order_id) AS orders,
        SUM(f.quantity) AS units,
        ROUND(SUM(f.net_amount), 2) AS net_revenue,
        ROUND(SUM(f.gross_margin), 2) AS gross_margin,
        ROUND(SAFE_DIVIDE(SUM(f.gross_margin), SUM(f.net_amount)), 4) AS margin_pct,
        CURRENT_TIMESTAMP() AS loaded_at
    FROM `odyssey_marts.fct_ventas` AS f
    WHERE f.order_date = DATE_SUB(CURRENT_DATE(), INTERVAL 1 DAY)
    GROUP BY f.order_date, f.channel
) AS source
ON target.report_date = source.report_date
AND target.channel = source.channel
WHEN MATCHED THEN
    UPDATE SET
        orders = source.orders,
        units = source.units,
        net_revenue = source.net_revenue,
        gross_margin = source.gross_margin,
        margin_pct = source.margin_pct,
        loaded_at = source.loaded_at
WHEN NOT MATCHED THEN
    INSERT (report_date, channel, orders, units, net_revenue, gross_margin, margin_pct, loaded_at)
    VALUES (source.report_date, source.channel, source.orders, source.units,
            source.net_revenue, source.gross_margin, source.margin_pct, source.loaded_at);
