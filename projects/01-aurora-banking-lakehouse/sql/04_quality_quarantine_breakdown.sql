-- Quarantine reasons ordered by frequency.
SELECT
    reason,
    COUNT(*) AS quarantined_transactions,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS pct_of_quarantine
FROM (
    SELECT explode(reasons) AS reason
    FROM silver_quarantine
)
GROUP BY reason
ORDER BY quarantined_transactions DESC;
