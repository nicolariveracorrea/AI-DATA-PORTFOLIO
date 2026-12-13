-- Merchant risk ranking produced by the gold layer.
SELECT
    merchant_id,
    merchant_name,
    merchant_category,
    merchant_country AS country,
    txn_count,
    settled_amount,
    avg_ticket,
    chargeback_count,
    refund_count,
    ROUND(100.0 * chargeback_rate, 2) AS chargeback_rate_pct,
    ROUND(100.0 * refund_rate, 2) AS refund_rate_pct,
    risk_score,
    risk_band
FROM gold_merchant_risk
ORDER BY risk_score DESC, chargeback_count DESC, txn_count DESC
LIMIT 20;
