-- Spend by account, with each account's share of the total
SELECT account,
       COUNT(*)                                                   AS invoices,
       ROUND(SUM(amount), 2)                                      AS total,
       ROUND(100.0 * SUM(amount) / SUM(SUM(amount)) OVER (), 1)   AS share_pct
FROM entries
WHERE file_id = :file_id AND account IS NOT NULL
GROUP BY account
ORDER BY total DESC;
