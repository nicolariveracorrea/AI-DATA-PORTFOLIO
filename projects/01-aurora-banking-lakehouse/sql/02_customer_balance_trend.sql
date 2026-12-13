-- Largest customer balance moves versus the closest available date at least 7 days back.
WITH bounds AS (
    SELECT MAX(balance_date) AS as_of_date
    FROM gold_customer_balance_daily
),
current_balance AS (
    SELECT
        b.customer_id,
        b.currency,
        b.balance_date,
        b.ending_balance,
        b.net_change
    FROM gold_customer_balance_daily AS b
    CROSS JOIN bounds AS x
    WHERE b.balance_date = x.as_of_date
),
previous_candidates AS (
    SELECT
        b.customer_id,
        b.currency,
        b.balance_date,
        b.ending_balance,
        ROW_NUMBER() OVER (
            PARTITION BY b.customer_id, b.currency
            ORDER BY b.balance_date DESC
        ) AS rn
    FROM gold_customer_balance_daily AS b
    CROSS JOIN bounds AS x
    WHERE b.balance_date <= date_sub(x.as_of_date, 7)
),
previous_balance AS (
    SELECT customer_id, currency, ending_balance AS balance_7d_ago
    FROM previous_candidates
    WHERE rn = 1
)
SELECT
    c.customer_id,
    c.currency,
    c.balance_date,
    c.ending_balance,
    p.balance_7d_ago,
    ROUND(c.ending_balance - COALESCE(p.balance_7d_ago, c.ending_balance - c.net_change), 2)
        AS balance_change_7d
FROM current_balance AS c
LEFT JOIN previous_balance AS p
    ON c.customer_id = p.customer_id
    AND c.currency = p.currency
ORDER BY ABS(balance_change_7d) DESC
LIMIT 20;
