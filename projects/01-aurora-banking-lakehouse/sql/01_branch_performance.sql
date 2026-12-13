-- Monthly branch performance ranking.
-- Views are created by `python -m aurora.pipeline --stage sql`.
WITH monthly AS (
    SELECT
        date_trunc('month', txn_date) AS month,
        branch_id,
        branch_name,
        region,
        branch_country AS country,
        SUM(txn_count) AS txn_count,
        SUM(settled_count) AS settled_count,
        SUM(declined_count) AS declined_count,
        SUM(chargeback_count) AS chargeback_count,
        ROUND(SUM(settled_amount), 2) AS settled_amount,
        ROUND(SUM(settled_amount) / NULLIF(SUM(settled_count), 0), 2) AS avg_ticket
    FROM gold_daily_branch_kpis
    GROUP BY
        date_trunc('month', txn_date),
        branch_id,
        branch_name,
        region,
        branch_country
)
SELECT
    month,
    branch_id,
    branch_name,
    region,
    country,
    txn_count,
    settled_count,
    settled_amount,
    avg_ticket,
    ROUND(100.0 * chargeback_count / NULLIF(txn_count, 0), 2) AS chargeback_rate_pct,
    DENSE_RANK() OVER (PARTITION BY month ORDER BY settled_amount DESC) AS monthly_revenue_rank
FROM monthly
ORDER BY month DESC, monthly_revenue_rank
LIMIT 40;
