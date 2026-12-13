-- End-to-end row counts for a quick pipeline health check.
SELECT 'silver_transactions' AS dataset, COUNT(*) AS row_count FROM silver_transactions
UNION ALL
SELECT 'silver_quarantine' AS dataset, COUNT(*) AS row_count FROM silver_quarantine
UNION ALL
SELECT 'gold_daily_branch_kpis' AS dataset, COUNT(*) AS row_count FROM gold_daily_branch_kpis
UNION ALL
SELECT 'gold_customer_balance_daily' AS dataset, COUNT(*) AS row_count
FROM gold_customer_balance_daily
UNION ALL
SELECT 'gold_merchant_risk' AS dataset, COUNT(*) AS row_count FROM gold_merchant_risk;
