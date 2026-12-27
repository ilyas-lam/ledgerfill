-- Suppliers that need more than one account: where the simple rule goes wrong
WITH counts AS (
    SELECT supplier, account, COUNT(*) AS invoices
    FROM entries
    WHERE file_id = :file_id AND source IN ('file', 'person')
    GROUP BY supplier, account
),
ranked AS (
    SELECT *,
           SUM(invoices) OVER (PARTITION BY supplier)                              AS supplier_total,
           ROW_NUMBER() OVER (PARTITION BY supplier ORDER BY invoices DESC, account) AS position
    FROM counts
)
SELECT supplier,
       MAX(position)                                                               AS accounts_used,
       MAX(CASE WHEN position = 1 THEN account END)                                AS usual_account,
       ROUND(100.0 * MAX(CASE WHEN position = 1 THEN invoices END) / MAX(supplier_total), 1) AS usual_pct,
       MAX(supplier_total)                                                         AS invoices
FROM ranked
GROUP BY supplier
HAVING accounts_used > 1
ORDER BY usual_pct, supplier;
